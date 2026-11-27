import unittest
from pathlib import Path

from scripts.sqlite_test_support import build_resource


RESOURCE = Path(__file__).resolve().parents[2] / "examples/ui-vega/.datapath/resources/todos"


class TodoPriorityTest(unittest.TestCase):
    def test_form_event_history_and_wide_share_winner(self):
        db = build_resource(self, RESOURCE)
        self.assertEqual(
            db.execute("select name from sqlite_schema where type='table' order by name").fetchall(),
            [("todo_edits",), ("todo_list",)],
        )
        self.assertEqual(db.execute("select * from todo_priority_wide").fetchall(), [])
        db.execute("insert into todo_list(uuid, created_at, field, value) values('a','01','title','One')")
        db.execute("insert into todo_edits(uuid,created_at,row_id,field,version,value_json,override,source) "
                   """values ('e','02','a','title','02','"my title"','set','reviewer')""")
        db.executemany("insert into todo_list(uuid,created_at,task_uuid,field,value) values(?,?,?,?,?)", [
            ("b", "03", "a", "title", "Newest"), ("c", "03", "a", "done", "1")
        ])
        self.assertEqual(db.execute("select title, done from todo_priority_wide").fetchone(), ('"my title"', '1'))
        db.execute("insert into todo_edits(uuid,created_at,row_id,field,version,override,source) "
                   "values ('r','04','a','title','04','release','reviewer')")
        self.assertEqual(db.execute("select title, done from todo_priority_wide").fetchone(), ('"Newest"', '1'))
        self.assertEqual(db.execute("select version, effective_version,is_current from todo_field_history "
                                    "where field='title' order by version").fetchall(),
                         [('01','01',0),('02',None,0),('03','03',1),('04',None,0)])
        self.assertEqual(db.execute("select count(*) from todo_edit_violations").fetchone(), (0,))
        db.execute("update todo_edits set version='01' where uuid='e'")
        self.assertIsNotNone(db.execute("select message from todo_edit_violations").fetchone())
        self.assertIsNotNone(db.execute("select message from todo_write_violations").fetchone())
