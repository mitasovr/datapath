import json
from pathlib import Path
import unittest

from runtime.data.scripts.dbt_storage import deploy_resource
from scripts.sqlite_test_support import build_resource


RESOURCE = Path(__file__).resolve().parents[2] / "examples/ui-vega/.datapath/resources/todos"


class TodosBrowserTest(unittest.TestCase):
    def test_event_and_state_catalog_and_cells(self):
        db = build_resource(self, RESOURCE)
        catalog = "select table_name, relation_type, row_count from browse_table where kind='table' order by table_name"
        self.assertEqual(db.execute(catalog).fetchall(), [("todo_field_history", "view", 0), ("todo_list", "table", 0), ("todo_list_state", "view", 0), ("todo_list_wide", "view", 0), ("todo_priority_wide", "view", 0)])
        db.executemany("insert into todo_list(uuid, created_at, task_uuid, field, value) values(?,?,?,?,?)", [
            ("a", "1", None, "title", "First"), ("b", "2", "a", "title", "Second")])
        self.assertEqual(db.execute(catalog).fetchall(), [("todo_field_history", "view", 2), ("todo_list", "table", 2), ("todo_list_state", "view", 1), ("todo_list_wide", "view", 1), ("todo_priority_wide", "view", 1)])
        self.assertEqual(db.execute("select cell_value from browse_table where table_name='todo_list_state' and column_name='title' and kind='cell'").fetchone(), ("Second",))
        self.assertEqual(db.execute("select count(distinct row_key) from browse_table where table_name='todo_list' and kind='cell'").fetchone(), (2,))

    def test_wide_projection_builds_columns_and_keeps_latest_cell(self):
        db = build_resource(self, RESOURCE)
        database = Path(db.execute("pragma database_list").fetchone()[2])
        db.executemany("insert into todo_list(uuid, created_at, task_uuid, field, value) values(?,?,?,?,?)", [
            ("a", "1", None, "title", "First"),
            ("b", "1", None, "title", "Other"),
            ("c", "3", "a", "title", "Renamed"),
            ("d", "2", "a", "title", "Old"),
            ("e", "3", "a", "done", "1"),
            ("f", "3", "a", "done", None),
        ])
        db.commit()
        deploy_resource(RESOURCE, database)
        cols = db.execute("select column_name from browse_table where kind='column' "
                          "and table_name='todo_list_wide' order by column_ordinal").fetchall()
        self.assertEqual(cols, [("task_uuid",), ("title",), ("done",)])
        self.assertEqual(db.execute("select * from todo_list_wide order by task_uuid").fetchall(),
                         [("a", "Renamed", None), ("b", "Other", None)])
        db.execute("insert into todo_list(uuid,created_at,task_uuid,field,value) values('g','4','b','done','1')")
        self.assertEqual(db.execute("select done from todo_list_wide where task_uuid='b'").fetchone(), ("1",))

    def test_write_check_requires_creation_event_for_updates(self):
        db = build_resource(self, RESOURCE)
        index = json.loads((RESOURCE / "index.json").read_text())
        action = next(entry for entry in index["dataTypes"] if entry["type"] == "todo_action")
        db.execute('create temp view violations as select message from "' + action["writeCheck"] + '"')
        self.assertEqual(db.execute("select message from violations").fetchall(), [])
        db.execute("insert into todo_list(uuid, task_uuid, field, value) values ('a', null, 'title', 'First')")
        db.execute("insert into todo_list(uuid, task_uuid, field, value) values ('b', 'a', 'done', '1')")
        self.assertEqual(db.execute("select message from violations").fetchall(), [])
        db.execute("insert into todo_list(uuid, task_uuid, field, value) values ('c', 'missing', 'title', 'Rename')")
        self.assertIn("missing", db.execute("select message from violations").fetchone()[0])
