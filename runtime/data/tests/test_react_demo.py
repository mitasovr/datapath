import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from runtime.data.scripts.dbt_storage import dbt_executable, deploy_resource


RESOURCE = Path(__file__).resolve().parents[3] / "examples/ui-vega/.datapath/resources/react_demo"


@unittest.skipUnless(dbt_executable(), "requires dbt-sqlite")
class ReactDemoTest(unittest.TestCase):
    def test_latest_selection_and_history_survive_redeployment(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "react_demo.sqlite"
            deploy_resource(RESOURCE, database)
            with closing(sqlite3.connect(database)) as db, db:
                self.assertIsNone(db.execute("select * from current_selection").fetchone())
                # Fast edits can share a timestamp. The last insert must win.
                db.executemany(
                    "insert into selection_events (uuid, created_at, period, seats) values (?, ?, ?, ?)",
                    [("b", "2026-01-01", "monthly", 5), ("a", "2026-01-01", "yearly", 2)],
                )
            deploy_resource(RESOURCE, database)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual(db.execute("select count(*) from selection_events").fetchone(), (2,))
                self.assertEqual(db.execute("select period, seats from current_selection").fetchall(),
                                 [("yearly", 2)])
