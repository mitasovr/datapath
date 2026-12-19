"""Offline venv integration tests using a synthetic Python Airbyte distribution."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch, Mock

from runtime.data.scripts import resource_events as events
from runtime.contracts.connections import bindings

CLI = Path(__file__).resolve().parents[1] / "datapath.py"
SOURCE = """
import json,sys
def main():
    stream = {"name":"demo","supported_sync_modes":["full_refresh"],"json_schema":{
        "type":"object","properties":{"id":{"type":"integer"}}}}
    messages = {
        "spec":{"type":"SPEC","spec":{"connectionSpecification":{"type":"object"}}},
        "discover":{"type":"CATALOG","catalog":{"streams":[stream]}},
        "read":{"type":"RECORD","record":{"stream":"demo","emitted_at":1,"data":{"id":42}}},
    }
    print(json.dumps(messages[sys.argv[1]]))
"""


class ConnectorRegistryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="connector test ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.state = self.root / "instances/local"
        self.registry = self.state / "connectors.json"

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, CLI, "connectors", *args, "--instance", "local"],
                                env={**os.environ, "DATAPATH_DATA_HOME":str(self.root),
                                     "PIP_NO_INDEX":"1", "PIP_FIND_LINKS":self.root.as_uri()}, text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr[-700:])
        return result.stdout

    def wheel(self, name, version="1.0", code=SOURCE):
        dist = name.replace("-", "_") + "-" + version
        path = self.root / (dist + "-py3-none-any.whl")
        with zipfile.ZipFile(path, "w") as archive:
            info = dist + ".dist-info/"
            archive.writestr("demo.py", code)
            archive.writestr(info+"METADATA", f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")
            archive.writestr(info+"entry_points.txt", f"[console_scripts]\n{name} = demo:main\n")
            archive.writestr(info+"WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
            archive.writestr(info+"RECORD", "")
        return path

    def test_isolation_and_rollback(self):
        self.cli("install", "source-one", "--wheel", self.wheel("source-one"))
        self.cli("install", "source-two", "--wheel", self.wheel("source-two"))
        data = json.loads(self.registry.read_text())
        self.assertEqual(json.loads(self.cli("list","--json")), data)
        self.assertNotEqual(data["source-one"]["environment"], data["source-two"]["environment"])
        for name, spec in data.items():
            env = self.state / "connectors" / spec["environment"]
            self.assertIn("include-system-site-packages = false", (env/"pyvenv.cfg").read_text())
            self.assertEqual(spec["version"],"1.0")
            self.assertTrue((env/"bin"/name).is_file())
        self.cli("install","source-one","--wheel",self.wheel("source-one","2.0","def main(): print('{}')"),ok=False)
        self.assertEqual(json.loads(self.registry.read_text()),data)

    def test_package_capabilities(self):
        caps = {"fileInputs":["filename"], "defaultNamespace":"demo", "requireStreamState":True}
        def package(options):
            code = SOURCE.replace('"connectionSpecification":{', '"connectionSpecification":{"x-datapath":' + repr(options) + ',')
            return self.wheel("source-demo", code=code)
        # A retired provider is replaceable without loading its implementation.
        self.state.mkdir(parents=True)
        self.registry.write_text(json.dumps({"source-demo":{"provider":"retired"}}))
        self.cli("list", ok=False)
        self.cli("install", "source-demo", "--wheel", package(caps))
        data = json.loads(self.registry.read_text())
        self.assertEqual(data["source-demo"]["capabilities"], caps)
        self.cli("install", "source-demo", "--wheel", package({"fileInputs":"filename"}), ok=False)
        self.assertEqual(json.loads(self.registry.read_text()), data)

    def test_bad_inputs(self):
        for args in [("../src",), ("source-demo","--package","-rfile"),
                     ("source-example",), ("source-test","--package","https://example.com")]:
            self.cli("install", *args, ok=False)
        self.assertFalse(self.registry.exists())

    def test_apply_and_registry_validation(self):
        from runtime.connectors import installed
        self.wheel("source-one")
        file = self.root / "sources.json"
        file.write_text(json.dumps({"source-demo": {
            "provider":"pypi", "package":"source-one", "version":"1.0", "entrypoint":"source-one"}}))
        first = self.cli("apply", file, "--json")
        self.assertEqual(self.cli("apply", file, "--json"), first)
        item, executable = installed(self.state, {"type":"source-demo"})
        self.assertEqual(executable.name, "source-one")
        item["environment"] = "../../outside"
        self.registry.write_text(json.dumps({"source-demo":item}))
        with self.assertRaises(ValueError):
            installed(self.state, {"type":"source-demo"})

    @unittest.skipUnless(importlib.util.find_spec("airbyte"), "requires requirements-airbyte.txt")
    def test_queue_and_version_pin(self):
        import sqlite3
        from contextlib import closing
        self.state.mkdir(parents=True)
        queue, dest = self.state/"queue", self.root/"dest.sqlite"
        catalog = self.root/"catalogs/demo.json"
        catalog.parent.mkdir()
        catalog.write_text(json.dumps({"streams":[{"stream":{"name":"demo","supported_sync_modes":["full_refresh"],
            "json_schema":{"type":"object","properties":{"id":{"type":"integer"}}}},
            "sync_mode":"full_refresh","destination_sync_mode":"append"}]}))
        index = {"storage":{"path":"dest.sqlite"},"eventSource":"jobs","connectors":{"demo":{"type":"source-demo"}},
                 "connections":{"feed":{"connector":"demo","destination":"runs","configuredCatalog":"catalogs/demo.json"}}}
        config = {"news":{"database":dest,"eventSource":"jobs","projectId":"example",
                           "connections":bindings(self.root,index)}}
        with closing(sqlite3.connect(dest)) as db:
            db.executescript("""
                create table jobs(event, unique_key, payload);
                create table runs(request_id text primary key, sync, status, records, finished_at);
                insert into jobs values('airbyte.sync','missing','{"connection":"feed"}');
            """)
            with patch.object(events, "read_airbyte") as read:
                events.poll(self.root,queue,config)
                read.assert_not_called()
            self.assertFalse(self.registry.exists())
            self.cli("install","source-demo","--wheel",self.wheel("source-demo"))
            db.execute("insert into jobs select event,'old',payload from jobs")
            db.commit()
            events.poll(self.root,queue,config,worker=Mock())
            self.cli("install","source-demo","--wheel",self.wheel("source-demo","2.0"))
            db.execute("insert into jobs select event,'new',payload from jobs limit 1")
            db.commit()
            with patch.dict(os.environ, {"DATAPATH_AIRBYTE_PYTHON":sys.executable}):
                events.poll(self.root,queue,config)
            self.assertEqual(db.execute("select request_id,status from runs order by rowid").fetchall(),
                             [("missing","failed"),("old","failed"),("new","success")])
            self.assertEqual(json.loads(db.execute("select records from runs where request_id='new'").fetchone()[0]),[{"id":42}])
