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

    def test_incremental_refresh(self):
        import sqlite3
        import re
        from contextlib import closing
        index = json.loads((RESOURCE / "index.json").read_text())
        self.assertEqual(index["connectors"], {"codex":{"type":"source-codex"}})
        connection, = index["connections"].values()
        self.assertEqual(connection["config"]["start_date"], "2026-12-01")
        catalog = json.loads((RESOURCE / connection["configuredCatalog"]).read_text())
        self.assertEqual({e["stream"]["name"] for e in catalog["streams"] if e["sync_mode"]=="incremental"},
                         {"session_history"})
        with closing(sqlite3.connect(":memory:")) as db:
            for name in ("sync_requests","session_snapshots","resource_events","sessions","detail","limits"):
                sql = (RESOURCE / f"dbt/models/{name}.sql").read_text().split("}}", 1)[1]
                sql = re.sub(r"{{ ref\('([a-z_]+)'\) }}", r"\1", sql)
                db.execute(f"create table {name} ({sql})" if name in ("sync_requests","session_snapshots")
                           else f"create view {name} as {sql}")
            def submit(key):
                db.execute("insert into sync_requests values(?,?,'sync')",(key,key))
            def save(key, version, history=None, status="success", boundary=""):
                rows = [{"stream":"sessions","data":{"id":"a","version":version,"name":"Title","project":"demo"}},
                        {"stream":"limits","data":{"used_percent":10,"start_date":boundary}},
                        {"stream":"usage_history","data":{"used_percent":5,"observed_at":"0"}}]
                if history:
                    rows.append({"stream":"session_history","data":{"id":"a","version":version,"items":history}})
                db.execute("insert into session_snapshots values(?,'codex',?,?,?)",
                           (key,status,key,json.dumps(rows)))
            submit("1")
            self.assertEqual(db.execute("select * from resource_events").fetchall(),
                             [("airbyte.sync","1",'{"connection":"codex"}')])
            self.assertEqual(db.execute("select status from sessions").fetchone()[0],"pending")
            save("1","v1","[1]")
            submit("2")
            save("2","v1")
            self.assertEqual(db.execute("select items from detail").fetchall(),[("[1]",)])
            submit("3")
            save("3","v2","[2]")
            submit("4")
            save("4","v3","[3]","failed")
            self.assertEqual(db.execute("select items from detail").fetchall(),[("[2]",)])
            status,items=db.execute("select status,items from sessions").fetchone()
            self.assertEqual(status,"failed")
            self.assertEqual(json.loads(items)[0]["name"],"Title")
            self.assertEqual([x["at"] for x in json.loads(db.execute("select items from limits").fetchone()[0])],
                             ["0","1","2","3"])
            submit("5")
            save("5",None,boundary="3")
            self.assertEqual([x["at"] for x in json.loads(db.execute("select items from limits").fetchone()[0])],
                             ["0","3","5"])
            self.assertEqual(db.execute("select * from detail").fetchall(),[])
