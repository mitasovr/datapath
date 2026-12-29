import importlib.util
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from runtime.data.scripts import resource_events as events
from runtime.data.scripts.connection_setup import Setup


class SetupTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.executable = Path(__file__).resolve().parents[3] / "connectors/source-sqlite/source_sqlite/source.py"
        installed = patch.object(events, "installed", return_value=({"environment":"fixture","capabilities":{"fileInputs":["path"]}}, self.executable))
        installed.start()
        self.addCleanup(installed.stop)
        self.queue = self.root / "resource-events.sqlite"
        self.path = self.root / "connections.json"
        self.binding = dict(manifest={"type":"source-sqlite"}, revision="v1", configuredCatalog={}, destination="runs")
        self.config = dict(projectId="p", database=self.root/"dest", connections={"feed":self.binding})
        self.run = Mock(return_value={"type":"object","required":["path"]})
        self.setup = Setup(self.root, self.run)
        revision = events.resolve_source(self.queue, ("p","news","feed"), self.binding)[0]
        self.job = (self.queue, "news", self.config, "one", "feed", revision)
        with closing(sqlite3.connect(self.config["database"])) as db:
            db.execute("create table runs(request_id text,sync text,status text,records text,finished_at text)")
        events.poll(self.root,self.queue,{})
        self.enqueue("one","feed")

    def enqueue(self,key,name):
        with closing(sqlite3.connect(self.queue)) as db:
            events.enqueue_sync(db,self.queue,("news","airbyte.sync",key),self.config,json.dumps({"connection":name}))

    def test_file_inputs_cannot_read_private_connection_files(self):
        path = self.root / "rest-connections/one.json"
        path.parent.mkdir()
        path.write_text("{}")
        link = self.root / "other.json"
        link.symlink_to(path)
        for value in (path,link):
            with self.assertRaises(ValueError):
                events.prepare_config({"path":str(value)},{"fileInputs":["path"]})

    def test_expired_job_cannot_save(self):
        self.setup.waiting(*self.job)
        with closing(sqlite3.connect(self.queue)) as db:
            events.complete(db, ("news","airbyte.sync","one"))
        prompt = self.setup.current()
        path = self.root/"items"
        path.touch()
        with self.assertRaises(ValueError):
            self.setup.answer(prompt["id"],{"path":str(path)})
        self.assertFalse(self.path.exists())


    def test_compiled_schema_avoids_subprocess(self):
        self.binding["emptyValid"] = False
        self.binding["connectionSchema"] = {"type":"object","required":["path"]}
        self.binding["config"] = {"path":"~/declared.sqlite"}
        self.path.write_text(json.dumps({"p":{"news":{"feed":{"config":{}}}}}))
        self.assertTrue(self.setup.waiting(*self.job))
        self.run.assert_not_called()
        self.assertEqual(self.setup.current()["schema"],self.binding["connectionSchema"])

    def test_file_capability_blocks_destination(self):
        self.assertTrue(self.setup.waiting(*self.job))
        with self.assertRaises(ValueError):
            self.setup.answer(self.setup.current()["id"], {"path":str(self.config["database"])})
        self.assertFalse(self.path.exists())

    def test_retry_and_save(self):
        self.assertTrue(self.setup.waiting(*self.job))
        prompt = self.setup.current()
        (self.root/"source").touch()
        params = {"path":str(self.root/"source")}
        self.assertNotIn("codeFile", prompt)
        self.assertFalse(list(self.root.glob("owner-*.txt")))
        self.run.side_effect = ValueError
        with self.assertRaises(ValueError):
            self.setup.answer(prompt["id"], params)
        self.assertFalse(self.path.exists())
        self.run.side_effect = None
        self.setup.answer(prompt["id"], params)
        self.assertEqual(self.run.call_args.kwargs["executable"], self.executable)
        self.assertEqual(json.loads(self.path.read_text())["p"]["news"]["feed"]["config"], params)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertIsNone(self.setup.current())
        self.assertFalse(self.setup.waiting(*self.job[:-1], events.resolve_source(self.queue,("p","news","feed"),self.binding)[0]))

    def test_cancel(self):
        self.setup.waiting(*self.job)
        self.setup.answer(self.setup.current()["id"], None)
        self.assertFalse(self.path.exists())
        with closing(sqlite3.connect(self.config["database"])) as db:
            self.assertEqual(db.execute("select request_id,status from runs").fetchone(), ("one","failed"))

    def test_independent_pending(self):
        self.config["connections"]["second"] = self.binding
        self.enqueue("two","second")
        for key,name in [("one","feed"),("two","second")]:
            self.setup.waiting(*self.job[:3], key, name, self.job[-1])
        for name in ["feed","second"]:
            prompt = self.setup.current()
            path = self.root/name
            path.touch()
            self.setup.answer(prompt["id"],{"path":str(path)})
        self.assertEqual(set(json.loads(self.path.read_text())["p"]["news"]),{"feed","second"})

    def test_queue_resume(self):
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        self.config["eventSource"] = "requests"
        with closing(sqlite3.connect(self.config["database"])) as db, db:
            db.execute("create table requests(event,unique_key,payload)")
            db.execute("insert into requests values ('airbyte.sync','one',?)",(json.dumps({"connection":"feed"}),))
        with ThreadPoolExecutor(1) as pool, patch.object(events,"read_airbyte",return_value={"state":[],"records":[1]}) as read:
            worker = events.SyncWorker(pool,setup=self.setup)
            def poll():
                events.poll(self.root,self.queue,{"news":self.config},worker=worker)
                pool.submit(lambda:None).result(timeout=3)
            poll()
            poll()
            read.assert_not_called()
            prompt = self.setup.current()
            path = self.root/"items"
            path.touch()
            self.setup.answer(prompt["id"],{"path":str(path)})
            poll()
            poll()
            read.assert_called_once()
            with closing(sqlite3.connect(self.config["database"])) as db:
                self.assertEqual(db.execute("select request_id,status from runs").fetchall(),[("one","success")])

    def test_wake_delivers_new_prompt(self):
        from concurrent.futures import ThreadPoolExecutor
        from http.client import HTTPConnection
        from runtime.data.scripts.connection_setup import serve
        from threading import Event
        import time

        (self.root/"compiled/frontend").mkdir(parents=True)
        (self.root/"runtime.env").write_text("DATAPATH_GRAPHQL_PORT=3281\nDATAPATH_BASE_PATH=/org/news/")
        self.binding["emptyValid"] = False
        self.binding["connectionSchema"] = {"type":"object","required":["path"]}
        ready = Event()
        with serve(self.root, self.setup), ThreadPoolExecutor(3) as pool:
            port = int((self.root/"compiled/frontend/connection-port.json").read_text())
            def post(body):
                with closing(HTTPConnection("127.0.0.1",port,timeout=2)) as conn:
                    conn.request("POST","/org/news/setup",json.dumps(body),{
                        "Origin":"http://127.0.0.1:3281","Content-Type":"application/json"})
                    response = conn.getresponse()
                    self.assertEqual(response.status,200)
                    return json.loads(response.read())

            def dispatch():
                ready.set()
                if self.setup.wake.wait(timeout=1):
                    events.poll(self.root,self.queue,{"news":self.config},
                                worker=events.SyncWorker(pool,setup=self.setup))

            listener = pool.submit(post,{"after":None})
            worker = pool.submit(dispatch)
            self.assertTrue(ready.wait(1))
            start = time.monotonic()
            post({"wake":True})
            self.assertEqual(listener.result(timeout=1)["name"],"feed")
            worker.result(timeout=1)
            self.assertLess(time.monotonic()-start,1)
            self.run.assert_not_called()

    def test_local_endpoint(self):
        from http.client import HTTPConnection
        from runtime.data.scripts.connection_setup import serve
        (self.root/"compiled/frontend").mkdir(parents=True)
        (self.root/"runtime.env").write_text("DATAPATH_GRAPHQL_PORT=3281")
        self.binding["config"] = {"path":"~/declared.sqlite"}
        self.path.write_text(json.dumps({"p":{"news":{"feed":{"config":{"private":"secret"}}}}}))
        revision = events.resolve_source(self.queue, ("p","news","feed"), self.binding)[0]
        self.setup.waiting(*self.job[:-1], revision)
        with serve(self.root, self.setup):
            port = int((self.root/"compiled/frontend/connection-port.json").read_text())
            def post(origin, body):
                with closing(HTTPConnection("127.0.0.1",port)) as conn:
                    conn.request("POST","/setup",json.dumps(body),{"Origin":origin,"Content-Type":"application/json"})
                    response = conn.getresponse()
                    return response.status,response.read()
            self.assertEqual(post("https://example.org",{})[0],403)
            origin = "http://localhost:3281"
            self.assertEqual(post(origin,{"wake":True})[0],200)
            self.assertTrue(self.setup.wake.is_set())
            status,data = post(origin,{"after":None})
            self.assertEqual(status,200)
            self.assertNotIn(b"secret", data)
            self.assertEqual(json.loads(data)["defaults"],self.binding["config"])
            self.assertEqual(post(origin,dict(id=json.loads(data)["id"],params=None))[0],200)
            self.assertEqual(post(origin,dict(id="expired",params=None))[0],422)

    def test_abandoned_prompt(self):
        self.setup.waiting(*self.job)
        self.setup.expire(float("inf"))
        self.assertIsNone(self.setup.current())
        self.assertFalse(self.path.exists())
        with closing(sqlite3.connect(self.config["database"])) as db:
            self.assertEqual(db.execute("select status from runs").fetchone(), ("failed",))

    @unittest.skipUnless(importlib.util.find_spec("airbyte"),"requires PyAirbyte")
    def test_declarative_check(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread
        from runtime.data.tests.test_airbyte_sync import AIRBYTE_FIXTURE
        import yaml
        requests = []
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                self.send_response(401 if "bad" in self.path else 200)
                self.send_header("Content-Type","application/json")
                self.end_headers()
                self.wfile.write(b'{"hits":[{"objectID":"1"}],"nbPages":1}')
            def log_message(self,*args):
                pass
        with HTTPServer(("127.0.0.1",0), Handler) as server:
            Thread(target=server.serve_forever,daemon=True).start()
            try:
                manifest = yaml.safe_load((AIRBYTE_FIXTURE/"connectors/hacker_news.yaml").read_text())
                requester = manifest["streams"][0]["retriever"]["requester"]
                requester["url_base"] = f"http://127.0.0.1:{server.server_port}/"
                requester["request_parameters"]["tags"] = "{{ config['tag'] }}"
                manifest["spec"]["connection_specification"].update(required=["tag"],properties={"tag":{"type":"string"}})
                raw = yaml.safe_dump(manifest)
                self.assertEqual(events.connector_job(raw,{},"schema")["required"],["tag"])
                with self.assertRaises(ValueError):
                    events.connector_job(raw,{"tag":"bad"},"check")
                self.assertIn("bad",requests[-1])
                events.connector_job(raw,{"tag":"good"},"check")
                self.assertIn("good",requests[-1])
            finally:
                server.shutdown()

    @unittest.skipUnless(importlib.util.find_spec("airbyte"),"requires PyAirbyte")
    def test_real_check(self):
        source = self.root/"items.db"
        with closing(sqlite3.connect(source)) as db:
            db.execute("create table items(id integer)")
        manifest = self.binding["manifest"]
        self.assertEqual(events.connector_job(manifest, {}, "schema", executable=self.executable)["required"], ["path"])
        events.connector_job(manifest, {"path":str(source)}, "check", executable=self.executable)
        source.write_bytes(b"invalid sqlite")
        with self.assertRaises(ValueError):
            events.connector_job(manifest, {"path":str(source)}, "check", executable=self.executable)
