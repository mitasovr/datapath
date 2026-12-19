import unittest
from unittest.mock import patch

from source_codex import SourceCodex, windows


class CodexTest(unittest.TestCase):
    def test_windows(self):
        value = {"primary":{"usedPercent":33, "windowDurationMins":300, "resetsAt":123},
                 "secondary":{"usedPercent":100}, "credits":{"balance":"secret"}}
        result = {"rateLimits":value, "rateLimitsByLimitId":{"codex":value,"extra":{"primary":{"usedPercent":0}}}}
        rows = windows(result)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0], dict(bucket="codex", window="primary", used_percent=33,
                                       duration_minutes=300, resets_at=123))
        self.assertEqual(rows[-1]["used_percent"], 0)
        self.assertEqual(windows({"rateLimits":value}), rows[:2])

    def test_no_fake_capacity(self):
        for result in ({}, {"rateLimits":{"primary":None}},
                       {"rateLimits":{"secondary":{"usedPercent":True}}}):
            with self.assertRaises(ValueError):
                windows(result)

    def test_reject_resource_commands(self):
        with patch("source_codex.fetch_limits") as fetch:
            with self.assertRaises(ValueError):
                SourceCodex().discover(None, {"command":"other"})
            fetch.assert_not_called()


class TransportTest(unittest.IsolatedAsyncioTestCase):
    async def test_fixed_sequence_and_notifications(self):
        import asyncio
        import json
        from unittest.mock import AsyncMock, Mock
        from source_codex import exchange
        reader = asyncio.StreamReader()
        writer = Mock(drain=AsyncMock())
        reader.feed_data(b'{"id":1,"result":{}}\n{"method":"other"}\n{"id":2,"result":{"rateLimits":{}}}\n')
        reader.feed_eof()
        self.assertEqual(await exchange(reader, writer), {"rateLimits":{}})
        requests = [json.loads(call.args[0]) for call in writer.write.call_args_list]
        self.assertEqual([r["method"] for r in requests], ["initialize","initialized","account/rateLimits/read"])
        self.assertEqual(requests[-1]["params"], {})

    async def test_rpc_failure_redacts_response(self):
        import asyncio
        from unittest.mock import AsyncMock, Mock
        from source_codex import exchange
        reader = asyncio.StreamReader()
        reader.feed_data(b'{"id":1,"error":{"message":"private"}}\n')
        reader.feed_eof()
        with self.assertRaisesRegex(ValueError, "^Codex rejected request$"):
            await exchange(reader, Mock(drain=AsyncMock()))


class HistoryTest(unittest.TestCase):
    def test_metadata_only(self):
        import json
        import tempfile
        from pathlib import Path
        from datetime import datetime
        from source_codex import history
        now = datetime.fromisoformat("2026-12-18T12:00:00+00:00")
        def event(at, value, kind="event_msg"):
            return json.dumps(dict(timestamp=at, type=kind, payload=dict(
                type="token_count", private="secret", rate_limits=dict(limit_id="codex",
                primary=dict(window_minutes=10080, used_percent=value, resets_at=123),
                secondary=dict(window_minutes=300, used_percent=4))))) + "\n"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sessions = root / "sessions/2025/01/01"
            sessions.mkdir(parents=True)
            a = event("2026-12-15T00:00:00Z", 50)
            b = event("2026-12-15T04:02:00Z", 0)
            (sessions / "a.jsonl").write_text(b + a + a + event("2026-12-14T01:00:00Z",True)
                + event("2026-12-10T01:00:00Z", 70, "response_item")
                + event("2026-09-10T01:00:00Z", 88) + event("2027-01-01T01:00:00Z", 99)
                + '{"payload":3,"type":"event_msg","token_count":"rate_limits"}\n{')
            (root / "outside.jsonl").write_text(event("2026-12-16T00:00:00Z", 45))
            (sessions / "link.jsonl").symlink_to(root / "outside.jsonl")
            rows = list(history(root, now))
            self.assertEqual(list(history(root, now, datetime.fromisoformat("2026-12-15T04:02:00Z"))), rows[1:])
            self.assertEqual([r["used_percent"] for r in rows], [50,0])
            self.assertEqual(rows[0], dict(observed_at="2026-12-15T00:00:00.000Z",
                bucket="codex", window="primary", used_percent=50, resets_at=123, duration_minutes=10080))

    def test_independent_selection(self):
        from types import SimpleNamespace
        from airbyte_cdk.models import SyncMode
        source = SourceCodex()
        streams = source.discover(None, {}).streams
        self.assertEqual([s.name for s in streams], ["limits","usage_history","sessions","session_history"])
        catalog = SimpleNamespace(streams=[SimpleNamespace(stream=streams[1], sync_mode=SyncMode.full_refresh)])
        with patch("source_codex.fetch_limits") as fetch, patch("source_codex.history",return_value=[]):
            self.assertEqual([m.state.stream.stream_descriptor.name for m in source.read(None,{},catalog)], ["usage_history"])
            fetch.assert_not_called()

    def test_start_date(self):
        source = SourceCodex()
        self.assertIn("start_date", source.spec(None).connectionSpecification["properties"])
        source.discover(None, {"start_date":"2024-02-29"})
        for value in ["2025-02-29","20241201","2024-1-2","",None,123]:
            with self.assertRaises(ValueError):
                source.discover(None, {"start_date":value})
