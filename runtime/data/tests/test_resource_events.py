import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from runtime.data.scripts import resource_events


class ResourceEventsTest(unittest.TestCase):
    def test_duplicates_and_failure_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "uploads.sqlite"
            with closing(sqlite3.connect(source)) as db, db:
                db.executescript("""
                    create view ready as select 'file.ready' as event,
                        'abc' as unique_key, '{"answer":42}' as payload;
                """)
            trigger = {"event": "file.ready", "attributes": {"select": "tag:upload+"}}
            resources = {
                "uploader": {"database": str(source), "eventSource": "ready", "triggers": [],
                             "attachments": []},
                **{name: {"database": str(root / f"{name}.sqlite"), "triggers": [trigger],
                          "attachments": ["uploader"]} for name in ("broken", "working")},
            }
            queue = root / "queue.sqlite"
            with patch.object(resource_events, "deploy_resource",
                              side_effect=[RuntimeError("dbt failed"), None]) as deploy:
                with self.assertLogs("datapath.resource_events", "ERROR"):
                    resource_events.poll(root, queue, resources)
                resource_events.poll(root, queue, resources)
            self.assertEqual(deploy.call_count, 2)
            self.assertEqual(deploy.call_args.args[0], root / "working")
            self.assertEqual(deploy.call_args.kwargs["variables"]["unique_key"], "abc")
            self.assertEqual(deploy.call_args.kwargs["variables"]["payload"], {"answer": 42})
            self.assertEqual(deploy.call_args.kwargs["attachments"], {"uploader": source})
