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
            "INSERT INTO budget_statement_imports VALUES (?, ?, ?)",
            [(upload, "2026-10-25", json.dumps(statement)) for upload in ("first", "second")],
        )
        self.assertEqual(
            db.execute(
                "SELECT table_name, count(DISTINCT row_key) FROM browse_table "
                "WHERE kind = 'cell' AND table_name LIKE 'icard%' GROUP BY table_name "
                "ORDER BY table_name"
            ).fetchall(),
            [(views[0], 16), (views[1], 16), (views[2], 2)],
        )

    def test_catalog_lists_both_relations_and_distinguishes_violations(self):
        db = build_resource(self, RESOURCE)
        catalog = (
            "SELECT table_name, relation_type, row_count FROM browse_table "
            "WHERE kind = 'table' AND table_name LIKE 'budget_statement_%' ORDER BY table_name"
        )
        self.assertEqual(
            db.execute(catalog).fetchall(),
            [("budget_statement_imports", "table", 0), ("budget_statement_violations", "view", 0)],
        )
        invalid = ["31.02.2026 10:00", "Payment", "Example", "", 1, "EUR", None, None]
        statement = {"tables": [{"rows": [None] * 10 + [invalid, invalid]}]}
        db.execute(
            "INSERT INTO budget_statement_imports VALUES (?, ?, ?)",
            ("fixture", "2026-10-01", json.dumps(statement)),
        )
        self.assertEqual(
            db.execute(catalog).fetchall(),
            [("budget_statement_imports", "table", 1), ("budget_statement_violations", "view", 2)],
        )
        self.assertEqual(
            db.execute(
                "SELECT count(DISTINCT row_key), count(*) FROM browse_table "
                "WHERE kind = 'cell' AND table_name = 'budget_statement_violations'"
            ).fetchone(),
            (2, 4),
        )
