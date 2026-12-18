import importlib.util
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from runtime.data.scripts import resource_events

DASHBOARD = Path(__file__).resolve().parents[3] / "examples/ui-vega/.datapath/resources/dashboard"


class AirbyteSyncTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "news.sqlite"
        self.resources = {"dashboard": {"eventSource": "resource_events", "database": self.db}}
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""
                create table resource_events(event, unique_key, payload);
                insert into resource_events values ('airbyte.sync','one','{"sync":"front_page"}');
                create table airbyte_runs(request_id text primary key, sync text, status text,
                    records text, state text, finished_at text);
            """)

    def poll(self):
        resource_events.poll(DASHBOARD.parent, self.root / "queue", self.resources)

    def test_dashboard(self):
        manifest = json.loads((DASHBOARD / "index.json").read_text())
        self.assertEqual(manifest["eventSource"], "resource_events")
        self.assertTrue((DASHBOARD / "dbt/airbyte/front_page.yaml").is_file())
        self.assertIn("dashboard_refresh", (DASHBOARD / "ui/app.jsx").read_text())

    def test_committed_snapshot_survives_failure_and_replay(self):
        result = {"records": [{"objectID": "1"}], "state": {"cursor": "a"}}
        with patch.object(resource_events, "read_airbyte", side_effect=[result, RuntimeError("offline")]) as read:
            self.poll()
            with closing(sqlite3.connect(self.root / "queue")) as queue, queue:
                queue.execute("update events set completed=0")
            self.poll()
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute("insert into resource_events select event,'two',payload from resource_events")
            with self.assertLogs("datapath.resource_events", "ERROR"):
                self.poll()
            self.poll()
            self.assertEqual(read.call_count, 2)
            self.assertEqual(read.call_args.args[-1], {"cursor": "a"})
        with closing(sqlite3.connect(self.db)) as db:
            rows = db.execute("select status,records from airbyte_runs order by rowid").fetchall()
            self.assertEqual([r[0] for r in rows], ["success", "failed"])
            self.assertEqual(json.loads(rows[0][1]), result["records"])

    def test_invalid_sync_cannot_select_external_manifest(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("update resource_events set payload=?", (json.dumps({"sync":"../escape"}),))
        with patch.object(resource_events, "read_airbyte") as read:
            with self.assertLogs("datapath.resource_events", "ERROR"):
                self.poll()
            read.assert_not_called()

    def test_worker_acknowledges_even_if_event_disappears(self):
        from concurrent.futures import ThreadPoolExecutor
        queue = self.root / "queue"
        with ThreadPoolExecutor(1) as pool, patch.object(resource_events, "read_airbyte", return_value={
            "records": [{"id": 1}], "state": []
        }):
            worker = resource_events.SyncWorker(pool)
            resource_events.poll(DASHBOARD.parent, queue, self.resources, worker=worker)
            pool.submit(lambda: None).result(timeout=5)
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute("delete from resource_events")
            resource_events.poll(DASHBOARD.parent, queue, self.resources, worker=worker)
            with closing(sqlite3.connect(queue)) as db:
                self.assertEqual(db.execute("select completed from events").fetchone(), (1,))


@unittest.skipUnless(importlib.util.find_spec("airbyte"), "requires requirements-airbyte.txt")
class ConnectorTest(unittest.TestCase):
    def test_snapshot_guards(self):
        from runtime.data.scripts import airbyte_read
        for manifest in ["type: A\ntype: B", "type: CustomRetriever", "class_name: custom"]:
            with self.assertRaises(ValueError):
                airbyte_read.load_manifest(manifest)
        with self.assertRaises(ValueError):
            airbyte_read.load_manifest("https://example.org")

    def test_protocol_errors_fail_closed(self):
        from runtime.data.scripts import airbyte_read
        for message in [{"trace": {"type": "ERROR"}}, {"trace": {"stream_status": {"status": "INCOMPLETE"}}}]:
            with self.assertRaises(ValueError):
                list(airbyte_read.messages([json.dumps(message)]))

    def test_connector_contract(self):
        import os
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from urllib.parse import parse_qs, urlsplit
        from runtime.data.scripts import airbyte_read

        requests = []
        story = {"objectID": "45", "title": "News", "created_at": "2026-01-01T00:00:00Z"}
        response = {"hits": [story], "nbPages": 1}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(urlsplit(self.path))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(response).encode())

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server, tempfile.TemporaryDirectory() as work:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            manifest = airbyte_read.load_manifest((DASHBOARD / "dbt/airbyte/front_page.yaml").read_text())
            manifest["streams"][0]["retriever"]["requester"]["url_base"] = f"http://127.0.0.1:{server.server_port}/"
            from contextlib import chdir
            try:
                with chdir(work), patch.dict(os.environ, {"DO_NOT_TRACK": "1"}):
                    source = airbyte_read.airbyte.get_source("source-datapath", source_manifest=manifest, config={})
                    source.check()
                    self.assertEqual(source.get_configured_catalog().streams[0].stream.name, "stories")
                    snapshot = airbyte_read.read(manifest, {}, [])
                    self.assertEqual(snapshot["records"], [story])
                    self.assertTrue(snapshot["state"])
                    self.assertEqual(requests[-1].path, "/search")
                    self.assertEqual(parse_qs(requests[-1].query), {"tags": ["front_page"], "hitsPerPage": ["100"]})
                    for hits in ([], [story, story], [{"objectID": "2"}]):
                        response["hits"] = hits
                        with self.assertRaises((ValueError, airbyte_read.jsonschema.ValidationError)):
                            airbyte_read.read(manifest, {}, snapshot["state"])
            finally:
                server.shutdown()
                thread.join()


class FrontPageTest(unittest.TestCase):
    def test_arrival_order_and_new_ids_since_last_success(self):
        sql = (DASHBOARD / "dbt/models/front_page.sql").read_text().split("\n", 1)[1]
        for name in ("sync_requests", "airbyte_runs"):
            sql = sql.replace("{{ ref('" + name + "') }}", name)
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("""
                create table sync_requests(uuid);
                create table airbyte_runs(request_id, sync, status, records, finished_at);
                create view front_page as
            """ + sql)

            def sync(key, records):
                db.execute("insert into sync_requests values (?)", (key,))
                db.execute("insert into airbyte_runs values (?, 'front_page', ?, ?, ?)",
                           (key, "success" if records else "failed", json.dumps(records), f"2026-01-0{key}T12:00:00Z"))
                rows = json.loads(db.execute("select stories from front_page").fetchone()[0])
                for row in rows:
                    arrival = {"a": 6 if int(key) >= 6 else 1, "b": 1, "c": 3, "d": 6}[row["objectID"]]
                    self.assertEqual(row["loaded_at"], f"2026-01-0{arrival}T12:00:00Z")
                return [(r["objectID"], r["is_new"]) for r in rows]

            a = {"objectID": "a", "created_at": "2026-01-02T11:00:00+02:00"}
            b = {"objectID": "b", "created_at": "2026-01-02T10:00:00Z"}
            self.assertEqual(sync("1", [a, b]), [("b", 0), ("a", 0)])
            sync("2", None)
            c = {"objectID": "c", "created_at": "2025-12-01T10:00:00Z"}
            current = [c, dict(b, points=15)]
            self.assertEqual(sync("3", current), [("c", 1), ("b", 0)])
            self.assertEqual(sync("4", None), [("c", 1), ("b", 0)])
            self.assertEqual(sync("5", current), [("c", 0), ("b", 0)])
            # A returning story starts a new run, even if it was in the first load.
            d = {"objectID": "d", "created_at": "2024-01-01T10:00:00Z"}
            self.assertEqual(sync("6", [b, d, c, a]), [("a", 1), ("d", 1), ("c", 0), ("b", 0)])
            self.assertEqual(sync("7", [a, b, c, d]), [("a", 0), ("d", 0), ("c", 0), ("b", 0)])
