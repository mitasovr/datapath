import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from codex_detail import sessions

ID = "01020304-1234-5678-abcd-000000000001"


class IncrementalTest(unittest.TestCase):
    def test_change_replay_and_removal(self):
        start = datetime(2026,12,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root/"sessions").mkdir()
            path = root/"sessions"/(ID+".jsonl")
            db = root/"state_5.sqlite"
            with closing(sqlite3.connect(db)) as conn:
                conn.executescript("""
                    create table threads(id, name, cwd, source, archived, created_at_ms, updated_at_ms, rollout_path);
                    create table thread_spawn_edges(parent_thread_id, child_thread_id, status);
                """)
                conn.execute("insert into threads values(?,?,?,?,?,?,?,?)",
                             (ID,"Title","/tmp/demo","cli",0,1,int(start.timestamp()*1000),str(path)))
                conn.execute("insert into threads values('01020304-1234-5678-abcd-000000000002','old','/tmp','cli',0,1,1,'bad')")
                conn.commit()
            def message(day, text):
                return json.dumps(dict(timestamp=day+"T00:00:00Z",type="response_item",
                    payload=dict(type="message",role="user",content=[dict(type="input_text",text=text)])))+"\n"
            path.write_text(message("2026-11-30","hidden")+message("2026-12-01","first"))
            index, changed, state = sessions(root,start,{})
            self.assertEqual([s["id"] for s in index],[ID])
            self.assertIn("first",json.dumps(changed))
            self.assertNotIn("hidden",json.dumps(changed))
            with patch("codex_detail.extract",side_effect=AssertionError):
                self.assertEqual(sessions(root,start,state)[1],[])
            with path.open("a") as f:
                f.write(message("2026-12-02","second"))
            current, changed, checkpoint = sessions(root,start,state)
            self.assertIn("second",json.dumps(changed))
            self.assertNotEqual(current,index)
            path.unlink()
            path.symlink_to(db)
            self.assertNotIn("version",sessions(root,start,checkpoint)[0][0])
            path.unlink()
            self.assertEqual(sessions(root,start,checkpoint)[1],[])
            with closing(sqlite3.connect(db)) as conn:
                conn.execute("delete from threads")
                conn.commit()
            self.assertEqual(sessions(root,start,checkpoint),([],[],{}))

    def test_stream_state_round_trip(self):
        from types import SimpleNamespace
        from airbyte_cdk.models import SyncMode
        from source_codex import SourceCodex

        source = SourceCodex()
        config = {"start_date":"2026-12-01"}
        streams = source.discover(None, config).streams
        catalog = SimpleNamespace(streams=[
            SimpleNamespace(stream=s, sync_mode=SyncMode.incremental if s.name == "session_history"
                            else SyncMode.full_refresh)
            for s in streams if s.name in ("session_history","sessions")])
        versions = {ID:"version-1"}
        with patch("source_codex.codex_detail.sessions", return_value=([], [], versions)) as collect:
            messages = list(source.read(None, config, catalog))
            self.assertEqual(collect.call_args.args[1:3], (datetime(2026,12,1,tzinfo=timezone.utc),{}))
            states = [message.state for message in messages]
            self.assertEqual([s.stream.stream_descriptor.name for s in states], ["sessions","session_history"])
            list(source.read(None, config, catalog, states))
            self.assertEqual(collect.call_args.args[2], versions)
