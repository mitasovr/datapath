import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from runtime.data.scripts import resource_events


class ResourceEventsTest(unittest.TestCase):
    def test_worker_polls_without_a_setup_server(self):
        import json
        import sys
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            config = state / "resource-events.json"
            config.write_text(json.dumps({"generation": "one", "private": directory, "resources": {}}))
            (state / "runtime.env").write_text("DATAPATH_GRAPHQL_PORT=3281")
            (state / "compiled/frontend").mkdir(parents=True)
            with patch.object(sys, "path", [str(Path(resource_events.__file__).parent), *sys.path]), \
                    patch("socket.socket.bind", side_effect=AssertionError("unexpected listener")), \
                    patch.object(resource_events.time, "sleep", side_effect=lambda _: config.unlink()) as sleep:
                resource_events.main(state, "one")
            sleep.assert_called_once_with(2)
            self.assertTrue((state / "resource-events.sqlite").is_file())
            self.assertFalse((state / "compiled/frontend/connection-port.json").exists())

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

    def test_pdf_retries_and_dispatches_only_to_its_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "bank.sqlite"
            payload = {"select": "save_blocks", "layout": {"pages": [1, 2]},
                       "formats": {"operations": {"dsl": "version: 0", "schema": {}}}}
            with closing(sqlite3.connect(database)) as db, db:
                db.execute("create table outgoing(event, unique_key, payload)")
                db.execute("insert into outgoing values (?, ?, ?)",
                           ("pdf.extract", "file-hash", resource_events.json.dumps(payload)))
            resources = {"bank": {"database": str(database), "eventSource": "outgoing",
                                  "triggers": [], "attachments": []}}
            queue = root / "queue.sqlite"
            with patch.object(resource_events, "extract_pdf_blocks", create=True,
                              side_effect=[RuntimeError("unavailable"), {"operations": [{"amount": 1}]}]) as extract, \
                 patch.object(resource_events, "deploy_resource") as deploy:
                with self.assertLogs("datapath.resource_events", "ERROR"):
                    resource_events.poll(root, queue, resources)
                deploy.assert_not_called()
                resource_events.poll(root, queue, resources)
                resource_events.poll(root, queue, resources)
            self.assertEqual(extract.call_count, 2)
            deploy.assert_called_once()
            self.assertEqual(deploy.call_args.args[0], root / "bank")
            self.assertEqual(deploy.call_args.kwargs["selector"], "save_blocks")
            self.assertEqual(deploy.call_args.kwargs["variables"]["extraction_result"],
                             {"operations": [{"amount": 1}]})

    def test_loads_pdf_formats_by_statement_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            for statement in ("monthly_pdf", "other_pdf"):
                formats = project / "dbt/models/banking/icard/statements" / statement / "blocks/account"
                formats.mkdir(parents=True)
                (formats / "account.pdf-extract.yaml").write_text(f"id: {statement}")
                (formats / "account.schema.json").write_text('{"type":"array"}')
            loaded = resource_events.pdf_formats(project)
            self.assertEqual(loaded, {
                f"banking/icard/statements/{statement}": {
                    "account": {"dsl": f"id: {statement}", "schema": {"type": "array"}}
                }
                for statement in ("monthly_pdf", "other_pdf")
            })
