import json
from pathlib import Path
import sqlite3
import unittest

from scripts.sqlite_test_support import build_resource


RESOURCE = Path(__file__).resolve().parents[2] / "examples/ui-vega/.datapath/resources/uploader"


class UploaderBrowserTest(unittest.TestCase):
    def test_publishes_uploads_and_events_and_preserves_attachment(self):
        db = build_resource(self, RESOURCE)
        file_hash = "a" * 64
        db.execute(
            "INSERT INTO uploaded_files VALUES (?, ?, ?)",
            ("upload", "2026-10-25", json.dumps({"meta": {"sha256": file_hash}})),
        )
        db.commit()
        self.assertEqual(
            db.execute("SELECT table_name, relation_type, row_count FROM browse_table "
                       "WHERE kind = 'table' ORDER BY table_name").fetchall(),
            [("duplicate_uploads", "view", 0), ("ready_events", "view", 1),
             ("uploaded_files", "table", 1)],
        )
        self.assertEqual(
            db.execute("SELECT row_key FROM browse_table WHERE kind = 'cell' "
                       "AND table_name = 'ready_events' AND column_name = 'unique_key'").fetchall(),
            [(json.dumps([["text", file_hash]], separators=(",", ":")),)],
        )
        attachment = sqlite3.connect(":memory:")
        self.addCleanup(attachment.close)
        database = db.execute("PRAGMA database_list").fetchone()[2]
        attachment.execute("ATTACH DATABASE ? AS uploader", (database,))
        self.assertEqual(attachment.execute("SELECT uuid FROM uploader.uploaded_files").fetchall(),
                         [("upload",)])
