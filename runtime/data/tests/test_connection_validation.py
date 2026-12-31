import importlib.util
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from runtime.data.scripts import resource_events as events


class ConnectionValidationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.executable = Path(__file__).resolve().parents[3] / "connectors/source-sqlite/source_sqlite/source.py"

    def test_file_inputs_cannot_read_private_connection_files(self):
        path = self.root / "rest-connections/one.json"
        path.parent.mkdir()
        path.write_text("{}")
        link = self.root / "other.json"
        link.symlink_to(path)
        for value in (path,link):
            with self.assertRaises(ValueError):
                events.prepare_config({"path":str(value)},{"fileInputs":["path"]})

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
        manifest = {"type": "source-sqlite"}
        self.assertEqual(events.connector_job(manifest, {}, "schema", executable=self.executable)["required"], ["path"])
        events.connector_job(manifest, {"path":str(source)}, "check", executable=self.executable)
        source.write_bytes(b"invalid sqlite")
        with self.assertRaises(ValueError):
            events.connector_job(manifest, {"path":str(source)}, "check", executable=self.executable)
