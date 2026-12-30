"""Portable dbt packages and deployment on disposable project copies."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

RUNTIME = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RUNTIME / "data/scripts"), str(RUNTIME / "cli")]
from compile_resources import compile_application
from validation import validate_application
from resource_package import pack, unpack, Problem
import manage


class ManagedProject(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.resource = self.root / "source"
        self.out = self.root / "compiled"
        self.index = {"id": "inventory", "version": "1.0.0", "manifestVersion": 1}
        self.write("index.json", json.dumps(self.index))

    def write(self, name, content):
        path = self.resource / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def compile(self, active=True):
        report, key = validate_application(self.resource, self.root)
        self.assertFalse(report.errors, report.diagnostics)
        compile_application(self.resource, self.out, key, "example", self.root)
        registry = self.out / "duckdb/inventory.json"
        self.assertEqual(registry.exists(), active)
        self.assertEqual((self.out / "duckdb-dbt/inventory/dbt").exists(), active)
        if active:
            spec = json.loads(registry.read_text())
            self.assertEqual(spec["ownerSchema"], "dp_inventory")
            self.assertEqual(spec["storage"], {"driver": "duckdb", "path": "project.duckdb"})
            self.assertTrue(spec["managed"])
            self.assertNotIn("legacyPath", spec)
            return spec

    def reject(self):
        self.assertTrue(validate_application(self.resource, self.root)[0].errors)
        with self.assertRaises(ValueError):
            compile_application(self.resource, self.out, "inventory", "example", self.root)

    def test_seed_model_combined_and_archive(self):
        self.write("dbt/seeds/items.csv", "id,label\n1,Mug\n")
        self.compile()
        self.write("dbt/models/catalog.sql", "select * from {{ ref('items') }}")
        self.compile()
        (self.resource / "dbt/seeds/items.csv").unlink()
        self.write("dbt/models/catalog.sql", "select 1 as id")
        self.compile()
        self.assertFalse((self.resource / "dbt/dbt_project.yml").exists())
        with self.assertRaises(Problem):
            unpack(pack(self.resource)[1], self.root / "untrusted", "inventory")

    def test_empty_disabled_and_ui(self):
        self.write("ui/app.js", "run()")
        self.write("index.json", json.dumps(dict(self.index, ui={"script": "ui/app.js"})))
        self.compile(False)
        self.write("dbt/models/.keep", "")
        self.write("dbt/target/models/stale.sql", "select 1")
        self.compile(False)
        self.write("dbt/models/old.sql", "{{ config(enabled=false) }}\nselect invalid")
        self.write("dbt/seeds/old_data.csv", "id\n1")
        self.write("dbt/dbt_project.yml", "name: inventory\nseeds:\n  inventory:\n    +enabled: false\n")
        self.compile(False)
        self.write("dbt/models/current.sql", "select 1 as id")
        self.compile()

    def test_invalid_project_and_legacy_storage(self):
        self.write("dbt/models/items.sql", "select 1 as id")
        for value in (None, {},
                      {"driver": "duckdb", "path": "data.duckdb"}):
            with self.subTest(storage=value):
                self.write("index.json", json.dumps(dict(self.index, storage=value)))
                self.reject()
                with self.assertRaises(Problem):
                    pack(self.resource)
        self.write("index.json", json.dumps(self.index))
        for config in ("", "[]", "name: [", "profile: datapath_sqlite", "model-paths: [../peer]",
                       "name: x\nname: y", "models: {+schema: dp_peer}", "seeds: {+enabled: 'no'}",
                       "config-version: 1", "target-path: ../outside", "vars: {date: 2020-01-01}",
                       "seeds: {inventory: {+fast: true}}", "models: {+enabled: null}",
                       "models: {+materialized: [view]}", "models: {+nonsense: true}"):
            with self.subTest(config=config):
                self.write("dbt/dbt_project.yml", config)
                self.reject()

    def test_literal_enablement_and_properties(self):
        self.write("dbt/models/items.sql", "{# {{ config(enabled=false) }} #}\nselect 1 as id")
        self.compile()
        self.write("dbt/models/items.sql", "{{ config({'enabled': false}) }} select 1 as id")
        self.compile(False)
        self.write("dbt/seeds/data.csv", "id\n1\n")
        self.write("dbt/models/properties.yml", "version: 2\nseeds:\n  - name: data\n    config: {enabled: false}\n")
        self.compile(False)
        self.write("dbt/models/items.sql", "{{ config(enabled=var('enabled')) }} select 1 as id")
        self.reject()

    def test_custom_paths_and_packages(self):
        self.write("dbt/dbt_project.yml", "model-paths: [queries]\nseed-paths: [data]\n")
        self.write("dbt/models/stale.sql", "select 1 as id")
        self.compile(False)
        self.write("dbt/queries/items.sql", "select 1 as id")
        self.write("dbt/packages.yml", "packages: []\n")
        self.compile()
        snapshot = self.out / "duckdb-dbt/inventory/dbt"
        self.assertIn("datapath_browse", (snapshot / "packages.yml").read_text())
        self.assertEqual((self.resource / "dbt/packages.yml").read_text(), "packages: []\n")

    def test_require_build_inputs_for_mounts_and_forms(self):
        source = RUNTIME.parent / "examples/basic/hacker_news"
        index = json.loads((source / "index.json").read_text())
        shutil.copytree(source / "rest", self.resource / "rest")
        for keys in (("restConnectors", "restConnections", "restMounts"), ("dataTypes",)):
            self.write("index.json", json.dumps({**self.index, **{k: index[k] for k in keys}}))
            self.write("schemas/read.json", (source / "schemas/read.json").read_text())
            self.reject()

    def test_no_python_model(self):
        self.write("dbt/models/.nested/items.py", "def model(dbt, session): pass")
        self.reject()

    def test_dbt_node_file_matching(self):
        self.write("dbt/models/#scratch.sql", "select 1")
        self.compile(False)
        self.write("dbt/models/items.SQL", "select 1 as id")
        self.compile()
        self.write("dbt/macros/nodes.yaml", "version: 2\nmodels:\n  - name: items\n    config: {enabled: false}\n")
        self.compile(False)

    @unittest.skipUnless(importlib.util.find_spec("pathspec"), "requires dbt pathspec")
    def test_ignored_properties_cannot_disable_models(self):
        self.write("dbt/models/items.sql", "select 1 as id")
        self.write("dbt/models/nodes.yml", "version: 2\nmodels:\n  - name: items\n    config: {enabled: false}\n")
        self.write("dbt/.dbtignore", "models/nodes.yml\n")
        self.compile()
        self.write("dbt/.dbtignore", "models/*.sql\n")
        self.compile(False)

    def test_explicit_sqlite_stays_separate(self):
        storage = {"driver": "sqlite", "path": "data.sqlite"}
        self.write("index.json", json.dumps(dict(self.index, storage=storage)))
        self.write("dbt/dbt_project.yml", "name: inventory\nprofile: datapath_sqlite\n")
        self.write("dbt/models/items.sql", "select 1 as id")
        self.compile(False)
        self.assertEqual(json.loads((self.out / "dbt/inventory/storage.json").read_text()), storage)

    def test_existing_managed_marker_and_unmapped_files(self):
        self.write("dbt/models/items.sql", "select 1 as id")
        self.compile()
        work = self.root / "work"
        state = manage.bind_instance(self.resource, work, "example", "inventory")
        marker = work / ".runtime-data/inventory/storage.json"
        marker.parent.mkdir(parents=True, exist_ok=True)
        existing = {"id": "inventory", "directory": "inventory", "driver": "duckdb", "path": "old.duckdb"}
        marker.write_text(json.dumps(existing))
        roots = manage.application_storage(self.resource, state, self.out, "inventory", register=True)
        self.assertEqual(json.loads(marker.read_text()), existing)
        spec = json.loads((self.out / "duckdb/inventory.json").read_text())
        folder = roots["inventory"] / "duckdb"
        folder.mkdir(parents=True)
        old = folder / "old.duckdb"
        old.write_bytes(b"old")
        self.assertEqual(manage.legacy_sources(roots, {"inventory": spec}), {"inventory": old})
        marker.write_text(json.dumps(dict(existing, path="different.duckdb")))
        with self.assertRaisesRegex(ValueError, "legacy"):
            manage.legacy_sources(roots, {"inventory": spec})
        marker.write_text(json.dumps(existing))
        (folder / "other.duckdb").write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "legacy"):
            manage.legacy_sources(roots, {"inventory": spec})

    def test_no_silent_cutover(self):
        self.write("dbt/models/items.sql", "select 1 as id")
        self.compile()
        data = self.root / "data"
        data.mkdir()
        (data / "events.sqlite").write_bytes(b"retained")
        spec = json.loads((self.out / "duckdb/inventory.json").read_text())
        with self.assertRaisesRegex(ValueError, "SQLite"):
            manage.legacy_sources({"inventory": data}, {"inventory": spec})
        self.assertEqual((data / "events.sqlite").read_bytes(), b"retained")
        (data / "events.sqlite").rename(data / "external.duckdb")
        with self.assertRaisesRegex(ValueError, "read-only"):
            manage.legacy_sources({"inventory": data}, {"inventory": spec})

    @unittest.skipUnless(os.environ.get("DATAPATH_DUCKDB_DBT"), "requires dbt-duckdb")
    def test_build_and_redeploy(self):
        import duckdb
        from dbt_storage import deploy_managed
        self.write("dbt/seeds/items.csv", "id,label\n1,Mug\n")
        self.write("dbt/models/catalog.sql", "select label from {{ ref('items') }}")
        self.write("dbt/models/cells.sql", "{{ datapath_browse.browse('catalog', 'label') }}")
        db = self.root / "project.duckdb"
        for attempt in range(2):
            if attempt:
                self.write("dbt/dbt_project.yml", "name: inventory\nmodels:\n  inventory:\n    +materialized: table\n")
            spec = self.compile()
            snapshot = self.out / "duckdb-dbt/inventory"
            (snapshot / "mounts.json").write_text(json.dumps(spec))
            if db.exists():
                shutil.copyfile(db, snapshot / "before.duckdb")
            deploy_managed(snapshot, db, None)
            with duckdb.connect(str(db)) as con:
                self.assertEqual(con.execute("from dp_inventory.catalog").fetchall(), [("Mug",)])
                self.assertTrue(con.execute("from dp_inventory.cells").fetchall())
                self.assertEqual(con.execute("select table_type from information_schema.tables "
                                             "where table_name='catalog'").fetchone()[0],
                                 "BASE TABLE" if attempt else "VIEW")
        self.assertFalse((self.resource / "dbt/packages.yml").exists())
        self.assertFalse((self.resource / "dbt/target").exists())
