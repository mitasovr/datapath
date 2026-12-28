import importlib.util
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from runtime.contracts.connections import bindings
from runtime.data.scripts import resource_events as events


@unittest.skipUnless(importlib.util.find_spec("airbyte_cdk"), "requires requirements-airbyte.txt")
class SQLiteSourceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.executable = Path(__file__).resolve().parents[1] / "source_sqlite/source.py"
        from source_sqlite.source import SourceSQLite
        self.options = SourceSQLite().spec(None).connectionSpecification["x-datapath"]
        item = {"environment":"fixture", "capabilities":self.options}
        installed = patch.object(events, "installed", return_value=(item, self.executable))
        installed.start()
        self.addCleanup(installed.stop)
        self.source = self.root / "source ?#.db"
        self.dest = self.root / "dest.db"
        self.queue = self.root / "queue"
        self.file = self.root / "connections.json"
        with closing(sqlite3.connect(self.source)) as db:
            db.executescript("""
                create table items(id integer, title text, secret text, derived as (secret));
                insert into items values(1,'first','private');
                create view exposed as select * from items;
            """)
        with closing(sqlite3.connect(self.dest)) as db:
            db.executescript("""
                create table runs(request_id text primary key, sync, status, records, finished_at);
                create table requests(event, unique_key, payload);
                insert into requests values('airbyte.sync','a','{"connection":"feed"}');
            """)
        self.connector = {"type": "source-sqlite"}
        self.catalog = self.root / "catalogs/feed.json"
        self.catalog.parent.mkdir()
        self.entries = [self.entry("items")]
        self.save_catalog()
        self.index = dict(storage={"path":"dest.db"}, eventSource="requests",
                          connectors={"local":self.connector},
                          connections={"feed":dict(connector="local", destination="runs", configuredCatalog="catalogs/feed.json")})
        self.params = {"path":str(self.source)}
        self.authorize()

    def entry(self, name):
        return {"stream": {"name": name, "supported_sync_modes": ["full_refresh"],
                           "json_schema": {"type":"object", "properties":{
                               "id":{"type":"integer"}, "title":{"type":["string","null"]}}}},
                "sync_mode":"full_refresh", "destination_sync_mode":"append"}

    def save_catalog(self):
        self.catalog.write_text(json.dumps({"streams":self.entries}))

    def authorize(self):
        self.file.write_text(json.dumps({"project":{"news":{"feed":{"config": self.params}}}}))

    def poll(self):
        config = dict(database=self.dest, projectId="project", eventSource="requests",
                      connections=bindings(self.root, self.index))
        events.poll(self.root, self.queue, {"news":config})
        with closing(sqlite3.connect(self.dest)) as db:
            return db.execute("select status,records from runs order by rowid desc").fetchone()

    def config(self):
        return self.params

    def test_lifecycle(self):
        from runtime.data.scripts.airbyte_read import get_source
        from airbyte_cdk.sources import Source
        from source_sqlite.source import SourceSQLite
        self.assertIsInstance(SourceSQLite(), Source)
        import os, sys
        env = patch.dict(os.environ, {"PATH": str(Path(sys.executable).parent) + os.pathsep + os.defpath})
        env.start()
        self.addCleanup(env.stop)
        source = get_source(self.connector, self.config(), self.executable)
        self.assertEqual(set(source.config_spec["required"]), {"path"})
        source.check()
        table, = source.discovered_catalog.streams
        self.assertEqual(table.name,"items")
        self.assertEqual(set(table.json_schema["properties"]), {"id","title","secret"})
        self.assertEqual([m.value for m in table.supported_sync_modes], ["full_refresh"])
        with self.assertRaises(ValueError):
            get_source({"type":"../../untrusted"}, self.config())

    def test_wal_snapshot(self):
        with closing(sqlite3.connect(self.source)) as db:
            db.execute("pragma journal_mode=wal")
            db.execute("insert into items values(2,null,'hidden')")
            db.commit()
            with patch.object(events, "read_airbyte", wraps=events.read_airbyte) as dispatch:
                status, records = self.poll()
                dispatch.assert_called_once()
            self.assertEqual(status, "success")
            self.assertEqual(json.loads(records), [{"id":1,"title":"first"},{"id":2,"title":None}])
        with closing(sqlite3.connect(self.queue)) as db:
            state, = db.execute("select state from airbyte_checkpoints").fetchone()
            self.assertEqual(json.loads(state)[0]["stream"]["stream_descriptor"]["name"], "items")

    def test_inline_config_without_private_file(self):
        import os
        from runtime.cli.resource_package import files_for
        self.file.unlink()
        self.index["connections"]["feed"]["config"] = {"path":"~/" + self.source.name}
        manifest = dict(manifestVersion=1, version="0.1.0", id="news", ui={"script":"ui/app.js"}, queries=[],
                        connectors=self.index["connectors"], connections=self.index["connections"])
        self.assertIn("catalogs/feed.json", files_for(manifest, trusted=True))
        with patch.dict(os.environ, {"HOME": str(self.root)}):
            self.assertEqual(self.poll()[0], "success")
        self.assertEqual(self.index["connections"]["feed"]["config"]["path"], "~/" + self.source.name)

    def test_no_config(self):
        self.file.unlink()
        self.assertEqual(self.poll(), ("failed", None))

    def test_projection_only_in_catalog(self):
        self.entries[0]["stream"]["json_schema"]["properties"]["secret"] = {"type":"string"}
        self.save_catalog()
        status, rows = self.poll()
        self.assertEqual(status, "success")
        self.assertEqual(json.loads(rows)[0]["secret"], "private")

    def test_no_create(self):
        self.source.unlink()
        self.assertEqual(self.poll(), ("failed", None))
        self.assertFalse(self.source.exists())

    def test_no_view(self):
        self.entries[0]["stream"]["name"] = "exposed"
        self.save_catalog()
        self.authorize()
        self.assertEqual(self.poll(), ("failed", None))

    def test_no_generated(self):
        self.entries[0]["stream"]["json_schema"]["properties"] = {"derived":{"type":"string"}}
        self.save_catalog()
        self.authorize()
        self.assertEqual(self.poll(), ("failed", None))

    def test_closed_contract(self):
        for extra in [dict(path="x"),dict(sql="delete from items"),dict(columns=["*"]),
                      dict(columns=["id","id"]), dict(table="sqlite_schema"),dict(columns=[])]:
            self.index["connectors"]["local"] = {**self.connector, **extra}
            with self.assertRaises(ValueError):
                bindings(self.root, self.index)

    def test_read_only_handle(self):
        from source_sqlite.source import open_source
        with open_source(self.source) as db:
            self.assertEqual(db.execute("pragma query_only").fetchone()[0], 1)
            db.execute("pragma query_only=off")
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("delete from items")

    @unittest.skipUnless(importlib.util.find_spec("jsonschema"), "requires jsonschema")
    def test_schema(self):
        import jsonschema

        schema = json.loads((Path(__file__).parents[3] / "runtime/contracts/schemas/resource.schema.json").read_text())
        obj = {"$defs":schema["$defs"], **schema["properties"]["connectors"]}
        jsonschema.validate(self.index["connectors"], obj)

    def test_package(self):
        from runtime.cli.resource_package import files_for
        manifest = dict(manifestVersion=1, version="0.1.0", id="news", ui={"script":"ui/app.js"}, queries=[],
                        connectors=self.index["connectors"], connections=self.index["connections"])
        self.assertEqual(files_for(manifest, trusted=True), {"index.json", "ui/app.js", "catalogs/feed.json"})

    def test_queued_config_change(self):
        from unittest.mock import Mock
        worker = Mock()
        config = dict(database=self.dest, projectId="project", eventSource="requests",
                      connections=bindings(self.root, self.index))
        events.poll(self.root, self.queue, {"news":config}, worker=worker)
        self.params["path"] = str(self.root / "other.db")
        Path(self.params["path"]).write_bytes(self.source.read_bytes())
        self.authorize()
        self.assertEqual(self.poll(), ("failed", None))

    def test_limit(self):
        with closing(sqlite3.connect(self.source)) as db:
            db.executescript("""
                with recursive seq(i) as (select 1 union all select i+1 from seq where i<100000)
                insert into items select i, 'x', null from seq;
            """)
        self.assertEqual(self.poll(), ("failed", None))

    def test_self_source_rejected_without_receipt_or_retry(self):
        self.params["path"] = str(self.dest)
        self.authorize()
        self.assertIsNone(self.poll())
        with closing(sqlite3.connect(self.queue)) as db:
            self.assertEqual(db.execute("select completed from events").fetchone(), (1,))

    def test_compiled_resource(self):
        import shutil
        import sys
        with patch.object(sys, "path", [str(Path(events.__file__).parent), *sys.path]):
            from compile_resources import compile_project
        project = self.root / "project"
        resource = project / "resources/test_feed"
        example = Path(__file__).parents[3] / "runtime/data/tests/fixtures/airbyte"
        shutil.copytree(example, resource)
        (project / "project.json").write_text(json.dumps({
            "version": 1, "id": "project", "defaultResource": "test_feed",
            "data": {"path": "../data"},
            "resources": [{"path":"resources/test_feed", "prefix":"news"}],
        }))
        shutil.copytree(self.catalog.parent, resource / "catalogs", dirs_exist_ok=True)
        index = resource / "index.json"
        doc = json.loads(index.read_text())
        doc["connectors"] = self.index["connectors"]
        doc["connections"] = self.index["connections"]
        index.write_text(json.dumps(doc))
        compile_project(project, self.root / "compiled")
        registry = (self.root / "compiled/dbt/events.json").read_text()
        self.assertNotIn(str(self.source), registry)
        config = json.loads(registry)["test_feed"]
        self.assertEqual(config["connections"]["feed"]["configuredCatalog"]["streams"], self.entries)

    def multi(self):
        self.entries.append(self.entry("tags"))
        self.save_catalog()
        with closing(sqlite3.connect(self.source)) as db:
            db.execute("pragma journal_mode=wal")
            db.execute("create table tags(id integer, title text)")

    def test_multi(self):
        self.multi()
        status, rows = self.poll()
        self.assertEqual(status, "success")
        self.assertEqual(json.loads(rows), [{"stream":"items","namespace":None,"data":{"id":1,"title":"first"}}])
        with closing(sqlite3.connect(self.queue)) as db:
            state = json.loads(db.execute("select state from airbyte_checkpoints").fetchone()[0])
            self.assertEqual([(x["stream"]["stream_descriptor"]["name"], x["sourceStats"]["recordCount"])
                              for x in state], [("items",1),("tags",0)])
        with closing(sqlite3.connect(self.dest)) as db, db:
            db.execute("insert into requests select event,'b',payload from requests")
        with closing(sqlite3.connect(self.source)) as db:
            db.execute("drop table tags")
        self.assertEqual(self.poll(), ("failed", None))
        with closing(sqlite3.connect(self.queue)) as db:
            self.assertEqual(db.execute("select request_id from airbyte_checkpoints").fetchone(), ("a",))

    def test_consistent_snapshot(self):
        from source_sqlite import source as source_sqlite
        from contextlib import contextmanager
        self.multi()
        original = source_sqlite.open_source
        writes = []
        def change(sql):
            if sql.startswith("SELECT") and '"tags"' in sql and not writes:
                with closing(sqlite3.connect(self.source)) as writer, writer:
                    writer.execute("insert into tags values(3,'late')")
                    writes.append(True)
        @contextmanager
        def observed(path):
            with original(path) as db:
                db.set_trace_callback(change)
                yield db
        with patch.object(source_sqlite,"open_source",observed):
            from airbyte_cdk.models import ConfiguredAirbyteCatalogSerializer, Type
            catalog = ConfiguredAirbyteCatalogSerializer.load({"streams":self.entries})
            messages = list(source_sqlite.SourceSQLite().read(None, self.config(), catalog))
            self.assertEqual(sum(m.type == Type.RECORD for m in messages), 1)
            self.assertEqual(writes,[True])

    def test_catalog_guards(self):
        entry = self.entry("items")
        for entries in [[], [entry,entry], [dict(entry,sync_mode="incremental")],
                        [dict(entry,destination_sync_mode="overwrite")]]:
            self.entries = entries
            self.save_catalog()
            with self.assertRaises(ValueError):
                bindings(self.root,self.index)
        self.catalog.write_text('{"streams":[],"streams":[]}')
        with self.assertRaises(ValueError):
            bindings(self.root,self.index)

    def test_package_catalog_guards(self):
        from source_sqlite.contract import validate_entry
        entry = self.entry("items")
        for override in [{"name":"../table"}, {"namespace":"other"}]:
            with self.assertRaises(ValueError):
                validate_entry(dict(entry, stream={**entry["stream"], **override}))

    def test_explicit_main_namespace(self):
        self.entries[0]["stream"]["namespace"] = "main"
        self.save_catalog()
        self.assertEqual(self.poll()[0], "success")

    @unittest.skipUnless(importlib.util.find_spec("airbyte_protocol"), "requires Airbyte")
    def test_protocol(self):
        from airbyte_protocol.models import ConfiguredAirbyteCatalog
        self.multi()
        spec = bindings(self.root,self.index)["feed"]
        self.assertEqual(len(ConfiguredAirbyteCatalog.model_validate(spec["configuredCatalog"]).streams),2)

    def test_release_round_trip(self):
        from runtime.cli.resource_package import pack, unpack, Problem
        manifest = dict(manifestVersion=1, version="0.1.0", id="news", ui={"script":"ui/app.js"}, queries=[],
                        connectors=self.index["connectors"], connections=self.index["connections"])
        (self.root / "index.json").write_text(json.dumps(manifest))
        (self.root / "ui").mkdir()
        (self.root / "ui/app.js").write_text("export {};")
        _, archive = pack(self.root)
        out = self.root / "extracted"
        with self.assertRaises(Problem):
            unpack(archive, out, "news")
        unpack(archive, out, "news", trusted=True)
        self.assertEqual((out / "catalogs/feed.json").read_bytes(), self.catalog.read_bytes())
        self.assertFalse((out / self.file.name).exists())

    def test_two_catalogs_and_revision(self):
        other = self.root / "catalogs/other.json"
        other.write_text(json.dumps({"streams":[self.entry("other")]}))
        self.index["connections"]["second"] = dict(connector="local", destination="runs",
                                                    configuredCatalog="catalogs/other.json")
        before = bindings(self.root, self.index)
        self.entries.append(self.entry("tags"))
        self.save_catalog()
        after = bindings(self.root, self.index)
        self.assertEqual(before["second"], after["second"])
        self.assertNotEqual(before["feed"]["revision"], after["feed"]["revision"])

    @unittest.skipUnless(importlib.util.find_spec("yaml"), "requires PyYAML")
    def test_yaml(self):
        import yaml
        self.multi()
        path = self.catalog.with_suffix(".yaml")
        self.index["connections"]["feed"]["configuredCatalog"] = "catalogs/feed.yaml"
        path.write_text(yaml.safe_dump({"streams":self.entries}, sort_keys=False))
        self.assertEqual(self.poll()[0], "success")
        path.write_text("streams: []\nstreams: []")
        with self.assertRaises(ValueError):
            bindings(self.root, self.index)

    def test_second_stream_bad_type(self):
        self.multi()
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute("insert into tags values('not-an-id','bad')")
        self.assertEqual(self.poll(), ("failed", None))
        with closing(sqlite3.connect(self.queue)) as db:
            self.assertEqual(db.execute("select count(*) from airbyte_checkpoints").fetchone(), (0,))

    def test_partial_read_cannot_reuse_old_state(self):
        from contextlib import chdir
        from types import SimpleNamespace
        from airbyte_protocol.models import ConfiguredAirbyteCatalog
        from runtime.data.scripts import airbyte_read

        configured = {"streams": self.entries}
        stream = ConfiguredAirbyteCatalog.model_validate(configured).streams[0].stream
        source = SimpleNamespace(
            discovered_catalog=SimpleNamespace(streams=[stream]),
            executor=SimpleNamespace(execute=lambda args: [
                json.dumps({"type":"RECORD","record":{"stream":"items","data":{"id":1}}})
            ]),
        )
        previous = [{"type":"STREAM","stream":{"stream_descriptor":{"name":"items"},"stream_state":{}}}]
        with chdir(self.root), patch.object(airbyte_read, "get_source", return_value=source):
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                airbyte_read.read(self.connector, self.config(), previous, configured, capabilities=self.options)

    def test_connector_rejects_missing_column_without_runtime(self):
        from airbyte_cdk.models import ConfiguredAirbyteCatalogSerializer
        from source_sqlite.source import SourceSQLite
        self.entries[0]["stream"]["json_schema"]["properties"]["nonexistent"] = {"type":"string"}
        catalog = ConfiguredAirbyteCatalogSerializer.load({"streams":self.entries})
        with self.assertRaisesRegex(ValueError, "column"):
            list(SourceSQLite().read(None, self.config(), catalog))
