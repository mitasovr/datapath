from pathlib import Path
import json
import unittest

from scripts.sqlite_test_support import build_resource


RESOURCE = (
    Path(__file__).resolve().parents[2]
    / "examples/ui-vega/.datapath/resources/personal_budget"
)


class PersonalBudgetBrowserTest(unittest.TestCase):
    def test_catalog_publishes_all_icard_views(self):
        db = build_resource(self, RESOURCE)
        views = [
            "icard_transactions",
            "icard_xls_transaction_field_events",
            "icard_xls_unpacked_transactions",
        ]
        self.assertEqual(
            db.execute(
                "SELECT table_name, row_count FROM browse_table "
                "WHERE kind = 'table' AND relation_type = 'view' AND table_name LIKE 'icard%' "
                "ORDER BY table_name"
            ).fetchall(),
            [(name, 0) for name in views],
        )
        payment = ["20.10.2026 14:35", "Payment", "Example", "", 4.5, "EUR", None, None]
        statement = {"tables": [{"rows": [None] * 10 + [payment]}]}
        db.executemany(
            "INSERT INTO icard_uploaded_statements VALUES (?, ?, ?)",
            [(upload, "2026-10-25", json.dumps(statement)) for upload in ("first", "second")],
        )
        self.assertEqual(
            db.execute(
                "SELECT table_name, count(DISTINCT row_key) FROM browse_table "
                "WHERE kind = 'cell' AND table_name IN (?, ?, ?) GROUP BY table_name "
                "ORDER BY table_name",
                views,
            ).fetchall(),
            [(views[0], 16), (views[1], 16), (views[2], 2)],
        )

    def test_catalog_exposes_uploader_imports_and_has_no_direct_upload(self):
        manifest = json.loads((RESOURCE / "index.json").read_text())
        self.assertNotIn("dataTypes", manifest)
        self.assertEqual(manifest["storage"]["attachments"], ["uploader"])
        db = build_resource(self, RESOURCE)
        self.assertEqual(
            db.execute("SELECT table_name FROM browse_table WHERE kind = 'table' "
                       "AND table_name IN ('budget_statement_imports', 'budget_statement_violations', "
                       "'icard_uploaded_statements', 'icard_upload_account_events', "
                       "'icard_upload_transaction_events') ORDER BY table_name").fetchall(),
            [("icard_upload_transaction_events",),
             ("icard_uploaded_statements",)],
        )
