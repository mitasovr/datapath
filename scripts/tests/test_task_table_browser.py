"""Verify the live task journal's table-browser projections in isolated SQLite."""
import json
from pathlib import Path
import unittest

from scripts.sqlite_test_support import build_resource


ROOT = Path(__file__).resolve().parents[2]
TRACKER = ROOT / "examples/basic/.datapath/resources/tasktracker"


class TaskTableBrowserTest(unittest.TestCase):
    def setUp(self):
        self.db = build_resource(self, TRACKER)
        self.db.executemany("insert into task_events(uuid, created_at, task_uuid, field, value) values (?, ?, ?, ?, ?)", [
            ("task-a", "2026-01-01", None, "title", "Test task"),
            ("z-status", "2026-01-02", "task-a", "status", "in_progress"),
            ("a-status", "2026-01-02", "task-a", "status", "verified"),
            ("desc", "2026-01-03", "task-a", "description", "A description"),
            ("clear", "2026-01-04", "task-a", "description", None),
            ("task-b", "2026-01-05", None, "title", "New task"),
            ("archive", "2026-01-06", "task-a", "deleted", "1"),
        ])

    def test_graphql_collections_match_sql_columns(self):
        metadata = json.loads((TRACKER / "hasura/subgraph.json").read_text())
        schema = metadata["objects"][0]["definition"]["schema"]["schema"]
        for name, spec in schema["object_types"].items():
            with self.subTest(collection=name):
                result = self.db.execute(f'select * from "{name}" limit 0')
                self.assertEqual({column[0] for column in result.description}, set(spec["fields"]))

    def test_each_table_publishes_its_actual_schema_and_values(self):
        for table in ("task_events", "task_timeline", "task_browser_snapshot"):
            with self.subTest(table=table):
                expected = self.db.execute(
                    "select name, cid, type from pragma_table_info(?)", (table,),
                ).fetchall()
                self.assertEqual(self.db.execute(
                    """select column_name, column_ordinal, declared_type from browse_table
                    where kind='column' and table_name=? order by column_ordinal""", (table,),
                ).fetchall(), expected)
                self.assertEqual(self.db.execute(
                    "select row_count from browse_table where kind='table' and table_name=?", (table,),
                ).fetchone(), self.db.execute(f'select count(*) from "{table}"').fetchone())

        raw_key, = self.db.execute("""select row_key from browse_table where kind='cell'
            and table_name='task_events' and column_name='uuid' and cell_value='task-a'""").fetchone()
        self.assertEqual(self.db.execute("""select cell_type, cell_value from browse_table where kind='cell'
            and table_name='task_events' and column_name='task_uuid' and row_key=?""", (raw_key,)).fetchone(),
            ("null", None))
        self.assertEqual(self.snapshot_cell("status"), ("text", "verified"))
        self.assertEqual(self.snapshot_cell("deleted"), ("text", "1"))
        self.assertEqual(self.snapshot_cell("description"), ("null", None))
        self.db.execute("insert into task_events(uuid, created_at, task_uuid, field, value) values ('restore', '2026-01-07', 'task-a', 'deleted', null)")
        self.assertEqual(self.snapshot_cell("deleted"), ("null", None))
        self.assertEqual(self.db.execute("""select row_count from browse_table
            where kind='table' and table_name='task_events'""").fetchone(), (8,))

    def test_timeline_creation_and_updates_share_a_pivot_key(self):
        rows = self.db.execute("""
            SELECT max(CASE WHEN column_name='uuid' THEN cell_value END),
                   max(CASE WHEN column_name='field' THEN cell_value END),
                   max(CASE WHEN column_name='value' THEN cell_value END)
            FROM browse_table WHERE kind='cell' AND table_name='task_timeline'
            GROUP BY row_key
        """).fetchall()
        self.assertIn(("task-a", "title", "Test task"), rows)
        self.assertIn(("task-a", "status", "verified"), rows)
        self.assertIn(("task-b", "title", "New task"), rows)
        self.assertEqual(len(rows), 7)

    def snapshot_cell(self, column):
        key, = self.db.execute("""select row_key from browse_table where kind='cell'
            and table_name='task_browser_snapshot' and column_name='uuid' and cell_value='task-a'""").fetchone()
        return self.db.execute("""select cell_type, cell_value from browse_table where kind='cell'
            and table_name='task_browser_snapshot' and row_key=? and column_name=?""", (key, column)).fetchone()
