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
        self.resources = {"dashboard": {
            "eventSource": "resource_events", "database": self.db, "projectId": "example",
            "connections": {
                name: {"manifest": "type: DeclarativeSource", "configuredCatalog": {"streams":[]}, "destination": dest, "revision": "v1"}
                for name, dest in [("front_page", "airbyte_runs"), ("other", "other_runs")]
            }
        }}
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""
                create table resource_events(event, unique_key, payload);
                insert into resource_events values ('airbyte.sync','one','{"connection":"front_page"}');
                create table airbyte_runs(request_id text primary key, sync text, status text,
                    records text, state text, finished_at text);
                create view front_page as select * from main.airbyte_runs;
                create table airbyte_checkpoints(unrelated text);
                create table other_runs(request_id text primary key, sync text, status text,
                    records text, finished_at text);
            """)

    def poll(self):
        resource_events.poll(DASHBOARD.parent, self.root / "queue", self.resources)

    def enqueue(self, key, **payload):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("insert into resource_events values ('airbyte.sync',?,?)", (key, json.dumps(payload)))

    def test_resource_defaults_and_owner_override(self):
        default = {"region":"eu","nested":{"enabled":True}}
        connection = self.resources["dashboard"]["connections"]["front_page"]
        connection["config"] = default
        self.enqueue("two", connection="other")
        with patch.object(resource_events, "read_airbyte", return_value={
                "records":[1],"state":[{"type":"LEGACY","data":{"cursor":1}}]}) as read:
            self.poll()
            self.assertEqual([c.args[-2] for c in read.call_args_list], [default, {}])
            self.enqueue("three", connection="front_page")
            connection["config"] = {"region":"changed"}
            self.poll()
            self.assertEqual(read.call_args.args[-2:], ({"region":"changed"}, []))
            self.enqueue("four", connection="front_page")
            (self.root / "connections.json").write_text(json.dumps({
                "example":{"dashboard":{"front_page":{"config":{"key":"override"}}}}}))
            self.poll()
            self.assertEqual(read.call_args.args[-2:], ({"key":"override"}, []))

    def test_shared_config_file(self):
        config = {"region":"eu","auth":{"key":"private-token"}}
        settings = self.root / "connections.json"
        settings.write_text(json.dumps({"example":{"dashboard":{"front_page":{"config":config}}}}))
        self.enqueue("two", connection="other")
        with patch.object(resource_events, "read_airbyte", return_value={
                "records":[1],"state":[{"type":"LEGACY","data":{"cursor":1}}]}) as read:
            self.poll()
            self.assertEqual([c.args[-2] for c in read.call_args_list], [config, {}])
            self.assertNotIn(b"private-token", (self.root / "queue").read_bytes())
            self.enqueue("next", connection="front_page")
            settings.write_text(json.dumps({"example":{"dashboard":{"front_page":{"config":{"region":"us"}}}}}))
            self.poll()
            self.assertEqual(read.call_args.args[-2:], ({"region":"us"}, []))

    def test_no_inline_destination_or_streams_in_settings(self):
        path = self.root / "connections.json"
        with patch.object(resource_events, "read_airbyte") as read:
            for n, value in enumerate([{"config":{}, "destination":"x"}, {"config":{}, "streams":[]}, {"config":[]}]):
                if n:
                    self.enqueue(str(n), connection="front_page")
                path.write_text(json.dumps({"example":{"dashboard":{"front_page":value}}}))
                with self.assertLogs("datapath.resource_events", "ERROR"):
                    self.poll()
            read.assert_not_called()

    def test_isolated_state_and_destination(self):
        self.enqueue("two", connection="other")
        self.enqueue("three", connection="front_page")
        self.enqueue("four", connection="other")
        def result(key):
            return {"records": [{"id": key}], "state": [{"type": "LEGACY", "data": {"cursor": key}}]}
        with patch.object(resource_events, "read_airbyte", side_effect=list(map(result, "abcd"))) as read:
            self.poll()
            self.poll()
            self.assertEqual([call.args[-1] for call in read.call_args_list],
                             [[], [], result("a")["state"], result("b")["state"]])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("select request_id,state from airbyte_runs").fetchall(),
                             [("one", None), ("three", None)])
            self.assertEqual(db.execute("select count(*) from other_runs").fetchone()[0], 2)

    def test_connection_only(self):
        for i, payload in enumerate([{"sync":"front_page"}, {"connection":"missing"},
                                     {"connection":"front_page","config":{}},
                                     {"connection":"front_page","state":[]},
                                     {"connection":"front_page","destination":"other_runs"}]):
            self.enqueue(str(i), **payload)
        with patch.object(resource_events, "read_airbyte", return_value={"records":[1],"state":[]}) as read:
            with self.assertLogs("datapath.resource_events", "ERROR"):
                self.poll()
            self.assertEqual(read.call_count, 1)
        with closing(sqlite3.connect(self.root / "queue")) as db:
            self.assertEqual(db.execute("select count(*) from events where completed=0").fetchone()[0], 0)

    def test_failed_write_rolls_back_checkpoint(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("create trigger fail before insert on airbyte_runs begin select raise(abort,'fail'); end")
        with patch.object(resource_events, "read_airbyte", return_value={
            "records":[1],"state":[{"type":"LEGACY","data":{"cursor":1}}]
        }) as read:
            with self.assertLogs("datapath.resource_events", "ERROR"):
                self.poll()
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute("drop trigger fail")
            self.poll()
            self.assertEqual([c.args[-1] for c in read.call_args_list], [[], []])

    def test_binding_revision_resets_state_and_stale_jobs_do_not_run(self):
        with patch.object(resource_events, "read_airbyte", return_value={
            "records":[1],"state":[{"type":"LEGACY","data":{"cursor":1}}]
        }) as read:
            self.poll()
            self.enqueue("stale", connection="front_page")
            resource_events.poll(DASHBOARD.parent, self.root / "queue", self.resources, worker=unittest.mock.Mock())
            self.resources["dashboard"]["connections"]["front_page"]["revision"] = "changed"
            self.enqueue("next", connection="front_page")
            with self.assertLogs("datapath.resource_events", "ERROR"):
                self.poll()
            self.assertEqual([c.args[-1] for c in read.call_args_list], [[], []])

    def test_pending_job_cannot_switch_project_or_database(self):
        for field in ("projectId", "database"):
            with self.subTest(field=field), patch.object(resource_events, "read_airbyte") as read:
                self.enqueue(field, connection="front_page")
                resource_events.poll(DASHBOARD.parent, self.root / "queue", self.resources, worker=unittest.mock.Mock())
                config = self.resources["dashboard"]
                with patch.dict(config, {field: str(self.root / "elsewhere")}):
                    self.poll()
                read.assert_not_called()
                self.assertFalse((self.root / "elsewhere").exists())
                with closing(sqlite3.connect(self.db)) as db:
                    self.assertEqual(db.execute("select count(*) from airbyte_runs").fetchone()[0], 0)

    def test_old_pending_job_is_retired_without_network_access(self):
        with closing(sqlite3.connect(self.root / "queue")) as db, db:
            db.executescript("""
                create table events(source_resource, event, unique_key, payload, completed,
                    primary key(source_resource,event,unique_key));
                insert into events values ('dashboard','airbyte.sync','one','{"sync":"front_page"}',0);
            """)
        with patch.object(resource_events, "read_airbyte") as read:
            self.poll()
            read.assert_not_called()
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("select status from airbyte_runs").fetchone(), ("failed",))

    def test_parallel_slots_serialize_by_connection(self):
        from concurrent.futures import Future
        self.enqueue("two", connection="front_page")
        self.enqueue("three", connection="other")
        executor = unittest.mock.Mock()
        futures = [Future(), Future(), Future()]
        executor.submit.side_effect = futures
        worker = resource_events.SyncWorker(executor)
        for _ in range(2):
            resource_events.poll(DASHBOARD.parent, self.root / "queue", self.resources, worker=worker)
        self.assertEqual([call.args[-3] for call in executor.submit.call_args_list], ["one","three"])
        futures[0].set_result(None)
        resource_events.poll(DASHBOARD.parent, self.root / "queue", self.resources, worker=worker)
        self.assertEqual(executor.submit.call_args.args[-3], "two")

    def test_private_checkpoint_does_not_follow_copied_receipts(self):
        import shutil
        result = {"records": [{"id": 1}], "state": [{"type":"LEGACY","data":{"cursor":"a"}}]}
        with patch.object(resource_events, "read_airbyte", return_value=result) as read:
            self.poll()
            clone = self.root / "clone.sqlite"
            shutil.copyfile(self.db, clone)
            self.db = clone
            self.resources["dashboard"]["database"] = clone
            self.enqueue("new-db", connection="front_page")
            self.poll()
            self.assertEqual(read.call_args.args[-1], [])

    def test_duplicate_payload_keys_rejected(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("update resource_events set payload=?", ('{"connection":"other","connection":"front_page"}',))
        with patch.object(resource_events, "read_airbyte") as read:
            self.poll()
            read.assert_not_called()

    def test_dashboard(self):
        manifest = json.loads((DASHBOARD / "index.json").read_text())
        self.assertEqual(manifest["eventSource"], "resource_events")
        self.assertTrue((DASHBOARD / "connectors/hacker_news.yaml").is_file())
        self.assertIn("dashboard_refresh", (DASHBOARD / "ui/app.jsx").read_text())

    def test_committed_snapshot_survives_failure_and_replay(self):
        result = {"records": [{"objectID": "1"}], "state": [{"type":"LEGACY","data":{"cursor":"a"}}]}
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
            self.assertEqual(read.call_args.args[-1], [{"type":"LEGACY","data":{"cursor":"a"}}])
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
    def test_state_protocol(self):
        from runtime.data.scripts.airbyte_read import merge_state
        def stream(name, n):
            return {"type":"STREAM","stream":{"stream_descriptor":{"name":name}, "stream_state":{"n":n}}}
        previous = [stream("a",1), stream("b",2)]
        self.assertEqual(merge_state(previous, stream("a",3)), [stream("a",3), stream("b",2)])
        for message in [{"type":"GLOBAL","global":{"stream_states":[]}}, {"type":"LEGACY","data":{"x":1}}]:
            self.assertEqual(merge_state(previous, message), [message])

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
            manifest = airbyte_read.load_manifest((DASHBOARD / "connectors/hacker_news.yaml").read_text())
            manifest["streams"][0]["retriever"]["requester"]["url_base"] = f"http://127.0.0.1:{server.server_port}/"
            from contextlib import chdir
            try:
                with chdir(work), patch.dict(os.environ, {"DO_NOT_TRACK": "1"}):
                    source = airbyte_read.airbyte.get_source("source-datapath", source_manifest=manifest, config={})
                    source.check()
                    self.assertEqual(source.get_configured_catalog().streams[0].stream.name, "stories")
                    configured = json.loads((DASHBOARD / "catalogs/front_page.json").read_text())
                    snapshot = airbyte_read.read(manifest, {}, [], configured)
                    self.assertEqual(snapshot["records"], [story])
                    self.assertTrue(snapshot["state"])
                    self.assertEqual(requests[-1].path, "/search")
                    self.assertEqual(parse_qs(requests[-1].query), {"tags": ["front_page"], "hitsPerPage": ["100"]})
                    import copy
                    configured_http = copy.deepcopy(manifest)
                    spec = configured_http["spec"]["connection_specification"]
                    spec["properties"]["tag"] = {"type":"string"}
                    requester = configured_http["streams"][0]["retriever"]["requester"]
                    requester["request_parameters"]["tags"] = "{{ config['tag'] }}"
                    airbyte_read.read(configured_http, {"tag":"from_settings"}, [], configured)
                    self.assertEqual(parse_qs(requests[-1].query)["tags"], ["from_settings"])
                    multiple = copy.deepcopy(manifest)
                    other = copy.deepcopy(multiple["streams"][0])
                    other["name"] = "other"
                    multiple["streams"].append(other)
                    narrow = copy.deepcopy(configured)
                    narrow["streams"][0]["stream"]["json_schema"] = {
                        "type":"object", "properties":{"title":{"type":"string"}}}
                    start = len(requests)
                    selected = airbyte_read.read(multiple, {}, [], narrow)
                    self.assertEqual(len(requests) - start, 1)
                    self.assertEqual(selected["records"], [{"title":"News"}])
                    self.assertEqual(len(selected["state"]), 1)
                    extra = copy.deepcopy(configured["streams"][0])
                    extra["stream"]["name"] = "missing"
                    with self.assertRaises(ValueError):
                        airbyte_read.read(multiple, {}, [], {"streams":[extra]})
                    extra["stream"]["name"] = "other"
                    both = airbyte_read.read(multiple, {}, [], {"streams":[*configured["streams"],extra]})
                    self.assertEqual({r["stream"] for r in both["records"]}, {"stories", "other"})
                    self.assertEqual(len(both["state"]), 2)
                    for hits in ([], [story, story], [{"objectID": "2"}]):
                        response["hits"] = hits
                        with self.assertRaises((ValueError, airbyte_read.jsonschema.ValidationError)):
                            airbyte_read.read(manifest, {}, snapshot["state"], configured)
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


class DeclarationTest(unittest.TestCase):
    def test_compiled_registry_and_package(self):
        import sys
        import zipfile
        import io
        from runtime.cli.resource_package import pack
        with patch.object(sys, "path", [str(Path(resource_events.__file__).parent), *sys.path]):
            from compile_resources import compile_project
            with tempfile.TemporaryDirectory() as work:
                output = Path(work) / "compiled"
                compile_project(DASHBOARD.parents[1], output)
                config = json.loads((output / "dbt/events.json").read_text())["dashboard"]
                binding = config["connections"]["front_page"]
                registry = json.loads((output / "dbt/events.json").read_text())
                packaged = registry["codex"]["connections"]
                self.assertTrue(packaged)
                for connection in packaged.values():
                    self.assertIsInstance(connection["manifest"], dict)
                    self.assertNotIn("connectionSchema", connection)
                if importlib.util.find_spec("airbyte"):
                    self.assertEqual(binding["connectionSchema"]["properties"], {})
                self.assertIn("DeclarativeSource", binding["manifest"])
                self.assertEqual(binding["configuredCatalog"]["streams"][0]["stream"]["name"], "stories")
                self.assertIn("catalogs/front_page.json", zipfile.ZipFile(io.BytesIO(pack(DASHBOARD)[1])).namelist())
                self.assertEqual(binding["destination"], "airbyte_runs")
                self.assertIn("connectors/hacker_news.yaml", zipfile.ZipFile(io.BytesIO(pack(DASHBOARD)[1])).namelist())

    def test_validate_bindings(self):
        from runtime.contracts.connections import bindings
        manifest = json.loads((DASHBOARD / "index.json").read_text())
        for field, value in [("connector","missing"), ("destination","../table"), ("config",[]), ("state",{})]:
            doc = json.loads(json.dumps(manifest))
            doc["connections"]["front_page"][field] = value
            with self.assertRaises(ValueError):
                bindings(DASHBOARD, doc)
        legacy = json.loads(json.dumps(manifest))
        spec = legacy["connections"]["front_page"]
        spec["catalog"] = spec.pop("configuredCatalog")
        with self.assertRaises(ValueError):
            bindings(DASHBOARD, legacy)
        manifest["connectors"]["hacker_news"]["file"] = "../secret.yaml"
        with self.assertRaises(ValueError):
            bindings(DASHBOARD, manifest)
