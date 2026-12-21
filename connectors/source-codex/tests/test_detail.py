import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from codex_detail import extract, open_rollout

ID = "01020304-1234-5678-abcd-000000000001"


def event(kind, **fields):
    return {"type":"event_msg","timestamp":"2026-12-18T12:00:00Z","payload":{"type":kind, **fields}}


def item(item_type, **fields):
    return event("item_completed", turn_id="a", item={"type":item_type, **fields})


class DetailTest(unittest.TestCase):
    def test_compaction_forms(self):
        raw = {"type":"compacted","payload":{"message":"private"}}
        replay = {"type":"response_item","payload":{"type":"compaction","encrypted_content":"private"}}
        before = extract([replay, event("task_started",turn_id="a")],ID)
        self.assertEqual([t["turn_id"] for t in before["turns"]], ["a"])
        self.assertEqual(before["items"][0]["turn_id"],"a")
        self.assertIn("before",before["items"][0]["text"])
        typed = item("ContextCompaction")
        for records in ([raw], [replay], [typed], [raw, typed], [raw, typed, raw]):
            rows = extract([event("task_started",turn_id="a"), *records],ID)["items"]
            self.assertEqual([r["action"] for r in rows], ["ContextCompaction"] * (2 if len(records)==3 else 1))
            self.assertEqual(rows[0]["turn_id"],"a")
            self.assertNotIn("private",json.dumps(rows))

    def test_command_details(self):
        cmd = """curl -fsS localhost:3281/graphql -H 'Authorization: Bearer auth_only' -d '{"query":"{sessions(limit:1){id}}","variables":"private"}' | python3 -c 'private'"""
        fallback = {"type":"response_item","payload":{"type":"function_call","name":"exec_command",
                    "arguments":json.dumps({"cmd":cmd})}}
        for record in [item("CommandExecution", command=["/bin/zsh","-lc",cmd]), fallback,
                       item("CommandExecution", command=["sh","-c",cmd+"\nprivate"])]:
            rows = extract([record],ID)["items"]
            self.assertEqual(rows[0]["text"],"curl")
            self.assertIn("POST localhost:3281/graphql",rows[0]["details"])
            self.assertIn("query sessions",rows[0]["details"])
            self.assertNotIn("auth_only",json.dumps(rows))
            self.assertIn("python3 -c",rows[0]["masked_command"])

    def test_safe_targets(self):
        def read(argv):
            rows = extract([item("CommandExecution",command=argv,aggregated_output="output_only")],ID)["items"]
            self.assertNotIn("output_only",json.dumps(rows))
            self.assertNotIn("private",rows[0].get("details",""))
            return rows[0].get("details","")
        self.assertIn("GET https://example.org/api",read(["curl","https://u:private@example.org/api?key=private#private"]))
        self.assertIn("PUT",read(["curl","-XPUT","-d","private","https://example.org/hooks/private"]))
        self.assertIn("git status",read(["git","status","--","private"]))
        self.assertFalse(read(["curl","--unknown","private"]))
        self.assertFalse(read(["curl","-H","https://private","$URL"]))
        self.assertFalse(read(["echo","private"]))
        self.assertIn("example.org",read(["curl","https://private.api.example.org/graphql","-d",'{"query":"{private}"}']))
        self.assertNotIn("GraphQL",read(["curl","localhost:3281/graphql","-d",'{"query":"{private!}"}']))

    def test_activity(self):
        logs = [
            event("task_started",turn_id="a"),
            {"type":"response_item","payload":{"type":"message","role":"user","content":[{"text":"duplicate"}]}},
            item("UserMessage",content=[{"type":"text","text":"Hello"},{"type":"skill","name":"docs"}]),
            item("Reasoning",raw_content="private"),
            item("CommandExecution", command=["cat","docs/SKILL.md"],parsed_cmd=[dict(type="read",path="docs/SKILL.md")],
                 exit_code=0,status="completed",aggregated_output="private"),
            item("FileChange",changes={"demo.py":{"type":"update","unified_diff":"private"}},status="completed"),
            item("McpToolCall",server="demo",tool="find",arguments={"secret":"private"}),
            item("SubAgentActivity",agent_thread_id=ID,kind="started"),
            item("AgentMessage",content=[{"type":"Text","text":"Result api_key=private"}]),
            {"type":"token_usage_record","payload":{"turn_id":"a","response_id":"x","usage":{"input_tokens":10,"output_tokens":5,"total_tokens":15}}},
            event("token_count",info={"last_token_usage":{"total_tokens":15}}),
            event("task_complete",turn_id="a",duration_ms=234),
        ]
        data = extract(logs,ID)
        self.assertNotIn("private",json.dumps(data))
        self.assertNotIn("duplicate",json.dumps(data))
        self.assertEqual(len(data["turns"]),1)
        self.assertEqual(data["turns"][0]["duration_ms"],234)
        self.assertEqual(sum(r["total_tokens"] for r in data["token_usage"]),15)
        self.assertTrue({"user","assistant","command","file","skill","tool","agent"} <= {r["kind"] for r in data["items"]})
        self.assertIn("demo.py",json.dumps(data))
        self.assertIn("docs/SKILL.md",json.dumps(data))

    def test_fallback_and_boundaries(self):
        data = extract([{"type":"response_item","payload":{"type":"message","role":role,
            "content":[{"type":"input_text","text":text}]}} for role,text in [
            ("developer","private"),("user","Hi"),("assistant","Hello")]], ID)
        self.assertEqual([x["text"] for x in data["items"]],["Hi","Hello"])
        with self.assertRaises(ValueError):
            with open_rollout(Path("/root"),Path("/outside"),ID): pass
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"sessions").mkdir()
            file = root/"outside.jsonl"
            file.write_text("private")
            link = root/"sessions"/(ID+".jsonl")
            link.symlink_to(file)
            with self.assertRaises((ValueError,OSError)):
                with open_rollout(root,link,ID): pass

    def test_partitioned_file_and_injected_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root/"sessions").mkdir()
            path = root/"sessions"/("rollout-"+ID+"_"+("a"*36)+".jsonl")
            path.touch()
            with open_rollout(root,path,ID) as stream:
                self.assertEqual(stream.read(),b"")
        data = extract([item("UserMessage",content=[dict(type="text",text="<environment_context>private"),dict(type="text",text="Hi")]),
                        item("CommandExecution", command=["cat","docs/SKILL.md"],parsed_cmd=[dict(type="read",path="docs/SKILL.md")],
                             status="failed",exit_code=1)],ID)
        self.assertNotIn("private",json.dumps(data))
        self.assertNotIn("SKILL.md read",json.dumps(data))

    def test_scrub_sensitive_values_and_patch_bodies(self):
        data = extract([
            item("UserMessage",content=[dict(type="text",text='Authorization: Bearer private\npassword="two private"')]),
            {"type":"response_item","payload":{"type":"custom_tool_call","name":"exec",
                "input":r"*** Update File: demo.py\n@@\n+private\n*** End Patch"}}],ID)
        self.assertNotIn("private",json.dumps(data))
        self.assertIn("demo.py",json.dumps(data))

    def test_start_date_keeps_turn_identity(self):
        from datetime import datetime, timezone
        start = datetime(2026, 12, 18, tzinfo=timezone.utc)
        before = dict(event("task_started", turn_id="first"), timestamp="2026-12-18T00:59:59+01:00")
        after = dict(event("task_complete"), timestamp="2026-12-18T00:00:00Z")
        tool = event("item_completed", turn_id="first", started_at_ms=1, item={"type":"UserMessage","content":[]})
        data = extract([before, after, tool, after], ID, start)
        self.assertEqual([(t["turn_id"],t["at"]) for t in data["turns"]], [("first",after["timestamp"])])
