"""Run against the packaged Rust extension and NDC executable."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[3]
HACKER_NEWS = ROOT / "examples/basic/.datapath/resources/hacker_news"
TARGET = ROOT / "runtime/duckdb-rest/target"
sys.path.insert(0, str(ROOT / "runtime"))
sys.path.insert(0, str(ROOT / "runtime/data/scripts"))
from contracts.connections import duckdb_storage
from contracts.rest import rest_bindings
from dbt_storage import deploy_resource


def registry(root, resource=HACKER_NEWS, index=None):
    if index is None:
        index = json.loads((resource / "index.json").read_text())
    path = root / (index["id"] + ".json")
    spec = {"storage": index["storage"], "managed": True, "rest": rest_bindings(resource, index)}
    path.write_text(json.dumps(spec))
    return path


def deploy(resource, db, mounts):
    with patch.dict(os.environ, REST_MOUNTS=str(mounts)):
        deploy_resource(resource, db, driver="duckdb", duckdb_extension=TARGET / "rest.duckdb_extension")


def run_sql(db, mounts, sql, *, check=True):
    return subprocess.run([
        os.environ["DUCKDB"], "-unsigned", "-init", os.devnull, "-no-agent", "-json", str(db), "-c",
        f"LOAD '{TARGET}/rest.duckdb_extension'; SET enable_external_access=false; SET lock_configuration=true; " + sql,
    ], env=dict(os.environ, REST_MOUNTS=str(mounts)), capture_output=True, text=True, check=check)


class JournalTest(unittest.TestCase):
    def test_legacy_manifest_rejected_with_and_without_journal(self):
        for extra in ({}, {"path": "news.duckdb"}):
            index = {"storage": {"driver": "duckdb", "manifest": "rest.yaml", **extra}}
            if extra:
                index["dataTypes"] = json.loads((HACKER_NEWS / "index.json").read_text())["dataTypes"]
            with self.subTest(storage=index["storage"]), self.assertRaises(ValueError):
                duckdb_storage(index)

    def test_one_connector_in_two_schemas_offline(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            db = root / "sales.duckdb"
            models = root / "dbt/models"
            models.mkdir(parents=True)
            for name in ("dbt_project.yml", "packages.yml"):
                shutil.copyfile(HACKER_NEWS / "dbt" / name, root / "dbt" / name)
            (models / "paired_orders.sql").write_text(
                "select n.id, s.amount from crm_north.orders n join crm_south.orders s using (id)")
            (root / "rest").mkdir()
            (root / "rest/crm.json").write_text(json.dumps({
                "parameters": {"api_key": {"type": "secret", "required": True}},
                "auth": {"type": "api_key", "header": "X-API-Key", "parameter": "api_key"},
                "check": {"table": "orders", "operation": "list"},
                "tables": {"orders": {"columns": {"id": "BIGINT", "amount": "DOUBLE"},
                                      "list": {"path": "/orders"}}},
            }))
            names = ("north", "south")
            mounts = registry(root, root, {
                "id": "sales",
                "restConnectors": {"crm": {"file": "rest/crm.json"}},
                "restConnections": {name: {"restConnector": "crm"} for name in names},
                "storage": {"driver": "duckdb", "path": db.name,
                            "restMounts": [{"restConnection": name, "schema": "crm_" + name} for name in names]},
            })
            deploy(root, db, mounts)
            run_sql(db, mounts, "select id, amount from paired_orders limit 0")
            views = json.loads(run_sql(db, mounts,
                "select schema_name, sql from duckdb_views() where view_name='orders' order by schema_name").stdout)
            self.assertEqual([v["schema_name"] for v in views], ["crm_north", "crm_south"])
            for view in views:
                self.assertIn(f"rest_scan('{view['schema_name']}.orders')", view["sql"])

    def test_managed_duckdb_without_rest(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            folder = root / "project"
            folder.mkdir()
            (folder / ".lock").touch()
            db = folder / "project.duckdb"
            (root / "mounts.json").write_text(json.dumps({"ownerSchema":"dp_notes"}))
            subprocess.run([os.environ["DUCKDB"], "-init", os.devnull, "-no-agent", str(db),
                            "-c", "create schema dp_notes"], check=True)
            project = root / "dbt"
            models = project / "models"
            models.mkdir(parents=True)
            for name in ("dbt_project.yml", "packages.yml"):
                shutil.copyfile(HACKER_NEWS / "dbt" / name, project / name)
            for name in ("read_events", "read_journal", "read_state"):
                shutil.copyfile(HACKER_NEWS / "dbt/models" / (name + ".sql"), models / (name + ".sql"))
            (models / "browse_table.sql").write_text("{{ datapath_browse.browse('read_events','uuid') }}")
            deploy_resource(root, db, driver="duckdb", schema="dp_notes")
            empty = subprocess.check_output([os.environ["DUCKDB"], "-init", os.devnull, "-no-agent", "-json", str(db),
                "-c", "select kind, count(*) n, max(row_count) total from dp_notes.browse_table group by kind order by kind"])
            self.assertEqual(json.loads(empty), [{"kind":"column","n":5,"total":None},{"kind":"table","n":1,"total":0}])
            subprocess.run([os.environ["DUCKDB"], "-init", "/dev/null", "-no-agent", str(db), "-c",
                "insert into dp_notes.read_events(uuid,created_at,id,is_read) values ('a','t','7',1)"], check=True)
            deploy_resource(root, db, driver="duckdb", schema="dp_notes")
            schema = {"schema": {"collections": [{"name": "read_state", "type": "state"}],
                      "object_types": {"state": {"fields": {"row_id": {}, "is_read": {}}}}}}
            (root / "notes.json").write_text(json.dumps({"storage": {"driver":"duckdb", "path":db.name},
                                                         "schema":schema, "managed":True, "ownerSchema":"dp_notes"}))
            with subprocess.Popen([TARGET / "debug/query", "serve"], stdout=subprocess.PIPE,
                    env=dict(os.environ, DUCKDB_REGISTRY=work, DUCKDB_FILES=work, BIND="127.0.0.1:0")) as server:
                try:
                    url = "http://" + server.stdout.readline().decode().strip() + "/ndc/notes/query"
                    query = {"fields":{k:{"type":"column","column":k} for k in ("row_id","is_read")},"limit":1}
                    req = Request(url, json.dumps({"collection":"read_state","query":query}).encode(),
                                  {"Content-Type":"application/json"})
                    with urlopen(req, timeout=6) as response:
                        self.assertEqual(json.load(response)[0]["rows"], [{"row_id":"7","is_read":"1"}])
                    # An unrelated REST source must not prevent local journal reads.
                    spec = json.loads((root / "notes.json").read_text())
                    index = json.loads((HACKER_NEWS / "index.json").read_text())
                    index["id"] = "notes"
                    spec["storage"]["restMounts"] = index["storage"]["restMounts"]
                    spec["rest"] = rest_bindings(HACKER_NEWS, index)
                    (root / "notes.json").write_text(json.dumps(spec))
                    with urlopen(req, timeout=6) as response:
                        self.assertEqual(json.load(response)[0]["rows"], [{"row_id":"7","is_read":"1"}])
                finally:
                    server.kill()

    def test_journal_macros_and_persistent_shape(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            db = root / "news.duckdb"
            mounts = registry(root)
            shutil.copytree(HACKER_NEWS / "dbt", root / "dbt")
            models = root / "dbt/models"
            (models / "mixed.sql").write_text("""
                select 9223372036854775807::bigint as id, 1.5::double as amount,
                       null::int as missing, '' as empty_text, 'A'::blob as content
            """)
            (models / "typed_browser.sql").write_text(
                "{{ datapath_browse.browse('mixed', 'id', parent='items') }}")
            (models / "typed_events.sql").write_text("""
                {{ config(materialized='table') }}
                select * from (values (null,'a','done',1,1),(null,'a','done',1,0),
                                      ('b','a','done',1,1),('b','a','done',2,null))
                    t(id, alt, attr, rev, flag)
            """)
            (models / "typed_state.sql").write_text("""
                {{ datapath_browse.wide('typed_events','id','attr','rev','flag',
                                         row_id_fallback='alt', column_order=['done','missing']) }}
            """)
            (models / "snap.sql").write_text("""
                select 'a' as id, 1 as rev, 'hello' as title, 3 as score, null::varchar as missing
            """)
            (models / "cells.sql").write_text("""
                {{ datapath_browse.to_journal('snap', row_id='id', version='rev') }}
            """)
            (models / "edits.sql").write_text("""
                select * from (values (null,'a',1,'set'),(null,'a',2,null),
                    ('x','a',1,'set'),('x','a',2,null),('x','a',3,'release'))
                    t(id, attr, rev, action)
            """)
            (models / "resolved.sql").write_text("""
                {{ datapath_browse.with_priority('edits','id','attr','rev','action') }}
            """)
            (models / "pivoted.sql").write_text("""
                {{ datapath_browse.wide('cells','row_id','field','version','value_json', order_by='version') }}
            """)
            deploy(root, db, mounts)

            def query(sql):
                return json.loads(subprocess.check_output([os.environ["DUCKDB"], "-init", "/dev/null",
                    "-no-agent", "-json", str(db), "-c", sql]))

            self.assertEqual(query("select cell_type as t, cell_value as v from typed_browser "
                                   "where kind='cell' order by column_ordinal"),
                             [{"t":"integer","v":"9223372036854775807"},{"t":"real","v":"1.5"},
                              {"t":"null","v":None},{"t":"text","v":""},{"t":"blob","v":"41"}])
            self.assertEqual(query("select parent_table from typed_browser where kind='table'"),
                             [{"parent_table":"items"}])
            self.assertEqual(query("select count(is_read) as n from read_state"), [{"n":0}])
            self.assertEqual(query("select * from typed_state order by id"),
                             [{"id":"a", "done":0, "missing":None}, {"id":"b", "done":None, "missing":None}])
            self.assertEqual(query("select * from pivoted"),
                             [{"row_id":"a", "title":'"hello"', "score":"3", "missing":"null"}])
            self.assertEqual(query("select id, effective_version as rev from resolved where is_current=1 order by rev"),
                             [{"id":None, "rev":1}, {"id":"x", "rev":2}])
            invalid = models / "invalid_order.sql"
            invalid.write_text("""{{ datapath_browse.wide('cells','row_id','field','version','value_json') }}""")
            with self.assertRaisesRegex(RuntimeError, "supply an order_by"):
                deploy(root, db, mounts)
            invalid.unlink()
            table = models / "read_events.sql"
            table.write_text(table.read_text().replace("is_read INTEGER", "is_read BIGINT"))
            with self.assertRaisesRegex(RuntimeError, "column mismatch"):
                deploy(root, db, mounts)

    def test_hacker_news_offline_redeploy_preserves_journal_and_requires_approval(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            db = root / "news.duckdb"
            mounts = registry(root)
            deploy(HACKER_NEWS, db, mounts)
            run_sql(db, mounts, """insert into read_events(uuid,created_at,id,is_read) values
                ('z','same','11',1),('a','same','11',0),('b','same','12',1),('c','same','13',1)""")
            deploy(HACKER_NEWS, db, mounts)
            run_sql(db, mounts, """insert into read_events(uuid,created_at,id,is_read) values
                ('d','same','11',1),('e','same','11',0)""")

            def query(sql):
                return json.loads(run_sql(db, mounts, sql).stdout)

            self.assertEqual(query("select uuid, event_order from read_events order by event_order"),
                             [{"uuid": key, "event_order": n} for n, key in enumerate("zabcde", 1)])
            self.assertEqual(query("select row_id, is_read from read_state order by row_id"),
                             [{"row_id": "11", "is_read": "0"}, {"row_id": "12", "is_read": "1"},
                              {"row_id": "13", "is_read": "1"}])
            run_sql(db, mounts, "select id, is_read from main.front_page limit 0")
            for table in ("hn.front_page", "main.live_stories", "main.front_page"):
                with self.subTest(table=table):
                    denied = run_sql(db, mounts, f"select id from {table} limit 1", check=False)
                    self.assertNotEqual(denied.returncode, 0)
                    self.assertIn("requires approval", denied.stderr)

            # The browser can inspect metadata and local journals even when live rows are denied.
            catalog = query("""set variable datapath_columns_browse_table = ['table_name','parent_table'];
                select table_name, parent_table from browse_table where kind='table' order by table_name""")
            self.assertEqual(catalog, [
                {"table_name": "front_page", "parent_table": ""},
                {"table_name": "live_stories", "parent_table": "front_page"},
                {"table_name": "read_events", "parent_table": "read_journal"},
                {"table_name": "read_journal", "parent_table": "read_state"},
                {"table_name": "read_state", "parent_table": "front_page"},
            ])
            for name, count in (("read_events", 6), ("read_journal", 6), ("read_state", 3)):
                with self.subTest(table=name):
                    meta, = query(f"select row_count, relation_sql from browse_table "
                                  f"where kind='table' and table_name='{name}'")
                    self.assertEqual(meta["row_count"], count)
                    self.assertIn(name, meta["relation_sql"])
                    columns = query(f"select column_name from browse_table where kind='column' "
                                    f"and table_name='{name}' order by column_ordinal")
                    cells = query(f"select row_key, column_name from browse_table where kind='cell' "
                                  f"and table_name='{name}' order by row_ordinal, column_ordinal")
                    self.assertEqual(len(set(c["row_key"] for c in cells)), count)
                    self.assertEqual([c["column_name"] for c in cells], [c["column_name"] for c in columns] * count)


if __name__ == "__main__":
    unittest.main()
