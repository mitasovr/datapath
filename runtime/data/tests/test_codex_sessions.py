"""Contract checks use synthetic metadata, never the developer's Codex history."""
import json
from pathlib import Path
import unittest


PROJECT = Path(__file__).resolve().parents[3] / "examples/ui-vega/.datapath"
RESOURCE = PROJECT / "resources/codex"


class CodexResourceTest(unittest.TestCase):
    def test_registered_worker_and_query(self):
        project = json.loads((PROJECT / "project.json").read_text())
        self.assertIn({"path": "resources/codex", "prefix": "codex"}, project["resources"])
        index = json.loads((RESOURCE / "index.json").read_text())
        bundle = (RESOURCE / index["ui"]["script"]).read_text()
        self.assertIn("codex__history__sessions", bundle)
        self.assertIn("codex__history__sessions", (RESOURCE / index["queries"][0]["file"]).read_text())
        self.assertNotIn("first_user_message", bundle)
        self.assertNotIn("rollout_path", bundle)

    def test_projection_and_refresh(self):
        import sqlite3
        from contextlib import closing
        index = json.loads((RESOURCE / "index.json").read_text())
        connection = index["connections"]["local_codex"]
        self.assertEqual(connection["config"], {"path":"~/.codex/state_5.sqlite"})
        self.assertEqual(index["connectors"][connection["connector"]], {"type": "source-sqlite"})
        catalog = json.loads((RESOURCE / connection["configuredCatalog"]).read_text())
        entry, = catalog["streams"]
        self.assertEqual(entry["stream"]["name"], "threads")
        self.assertEqual(set(entry["stream"]["json_schema"]["properties"]),
                         {"id", "name", "source", "archived", "created_at_ms", "updated_at_ms", "cwd"})
        with closing(sqlite3.connect(":memory:")) as db:
            for name in ("sync_requests", "session_snapshots", "resource_events", "sessions"):
                sql = (RESOURCE / f"dbt/models/{name}.sql").read_text().split("}}", 1)[1]
                for table in ("sync_requests", "session_snapshots"):
                    sql = sql.replace("{{ ref('" + table + "') }}", table)
                db.execute(f"create view {name} as {sql}" if name in ("sessions","resource_events")
                           else f"create table {name} ({sql})")
            db.execute("insert into sync_requests(uuid,created_at,feed) values('a','1','sessions')")
            self.assertEqual(db.execute("select * from resource_events").fetchone(),
                             ("airbyte.sync","a",'{"connection":"local_codex"}'))
            self.assertEqual(db.execute("select status,items from sessions").fetchone(), ("pending","[]"))
            row = dict(id="x",name="A",archived=0,source="vscode",created_at_ms=1,updated_at_ms=2,cwd="/private/home/demo")
            records = [row,dict(row,id="hidden",source='{"subagent":"review"}')]
            db.execute("insert into session_snapshots(request_id,sync,status,finished_at,records) values('a','local_codex','success','1',?)",
                       (json.dumps(records),))
            db.execute("insert into sync_requests(uuid,created_at,feed) values('b','2','sessions')")
            db.execute("insert into session_snapshots(request_id,sync,status,finished_at) values('b','local_codex','failed','2')")
            key,status,stamp,items = db.execute("select request_id,status,refreshed_at,items from sessions").fetchone()
            self.assertEqual((key,status,stamp), ("b","failed","1"))
            self.assertEqual(json.loads(items), [dict(id="x",name="A",archived=0,project="demo",created_at=1,updated_at=2)])

    def test_limits_independent_refresh(self):
        import sqlite3
        from contextlib import closing
        index = json.loads((RESOURCE / "index.json").read_text())
        connection = index["connections"]["codex_limits"]
        self.assertEqual(index["connectors"][connection["connector"]], {"type":"source-codex"})
        self.assertEqual(connection["destination"], "limit_snapshots")
        self.assertIn("codex__history__limits", (RESOURCE / index["ui"]["script"]).read_text())
        with closing(sqlite3.connect(":memory:")) as db:
            for name in ("sync_requests", "limit_snapshots", "resource_events", "limits"):
                sql = (RESOURCE / f"dbt/models/{name}.sql").read_text().split("}}", 1)[1]
                for table in ("sync_requests", "limit_snapshots"):
                    sql = sql.replace("{{ ref('" + table + "') }}", table)
                db.execute(f"create view {name} as {sql}" if name in ("limits","resource_events")
                           else f"create table {name} ({sql})")
            db.execute("insert into sync_requests values('a','1','limits')")
            self.assertEqual(db.execute("select payload from resource_events").fetchone()[0],
                             '{"connection":"codex_limits"}')
            db.execute("""insert into limit_snapshots values('a','codex_limits','success','1','[{"used_percent":12}]')""")
            db.execute("insert into sync_requests values('b','2','limits'),('c','3','sessions')")
            self.assertEqual(db.execute("select status from limits").fetchone()[0], "pending")
            db.execute("insert into limit_snapshots values('b','codex_limits','failed','2',null)")
            self.assertEqual(db.execute("select status,refreshed_at,items from limits").fetchone(),
                             ("failed","1",'[{"at":"1","rows":[{"used_percent":12}]}]'))
            db.execute("insert into sync_requests values('d','4','all')")
            self.assertEqual(sorted(db.execute("select unique_key,payload from resource_events where unique_key like 'd%'")), [
                ("d",'{"connection":"local_codex"}'), ("d:limits",'{"connection":"codex_limits"}')])
            db.execute("""insert into limit_snapshots values('d:limits','codex_limits','success','4','[{"used_percent":17}]')""")
            status, history = db.execute("select status,items from limits").fetchone()
            self.assertEqual(status,"success")
            self.assertEqual([x["at"] for x in json.loads(history)],["1","4"])
            catalog = json.loads((RESOURCE / connection["configuredCatalog"]).read_text())
            self.assertEqual([e["stream"]["name"] for e in catalog["streams"]],["limits","usage_history"])
            for key, stamp in (("e","6"),("f","8")):
                db.execute("insert into sync_requests values(?,?,'all')",(key,stamp))
                records = [{"stream":"limits","namespace":None,"data":{"used_percent":21}},
                           {"stream":"usage_history","namespace":None,"data":{"observed_at":"2","used_percent":13}}]
                db.execute("insert into limit_snapshots values(?,'codex_limits','success',?,?)",
                           (key+":limits", stamp, json.dumps(records)))
            items = json.loads(db.execute("select items from limits").fetchone()[0])
            self.assertEqual([row["at"] for row in items],["1","2","4","6","8"])
            self.assertEqual([row["rows"][0]["used_percent"] for row in items],[12,13,17,21,21])
