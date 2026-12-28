import sqlite3
import unittest
from pathlib import Path

from scripts.sqlite_test_support import model_sql


ROOT = Path(__file__).resolve().parents[2]
RESOURCE = ROOT / "examples/basic/.datapath/resources/tasktracker"


class TaskTimelineProjectionTests(unittest.TestCase):
    def test_projects_exactly_one_compact_row_per_journal_event(self):
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.execute(
            """
            create table task_events (
              uuid text primary key not null,
              created_at text not null,
              task_uuid text,
              field text not null,
              value text
            )
            """
        )
        connection.executemany(
            "insert into task_events values (?, ?, ?, ?, ?)",
            [
                ("root", "2026-01-01T00:00:00.000Z", None, "title", "Root"),
                ("child", "2026-01-01T00:00:00.000Z", None, "title", "Child"),
                ("relation", "2026-01-01T00:00:01.000Z", "child", "related_uuid", "root"),
                ("status", "2026-01-01T00:00:02.000Z", "child", "status", "in_progress"),
            ],
        )
        connection.execute("create view task_timeline as " + model_sql(RESOURCE, "task_timeline"))

        rows = connection.execute(
            """
            select event_uuid, uuid, task_id, created_at, event_order, field, value
            from task_timeline
            order by created_at, event_order
            """
        ).fetchall()

        self.assertEqual(len(rows), 4)
        self.assertEqual([row[0] for row in rows], ["root", "child", "relation", "status"])
        self.assertEqual([row[1] for row in rows], ["root", "child", "child", "child"])
        self.assertEqual(rows[-1][5:], ("status", "in_progress"))
        self.assertEqual(len({row[4] for row in rows}), 4)


if __name__ == "__main__":
    unittest.main()
