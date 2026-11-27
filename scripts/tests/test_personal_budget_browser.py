from pathlib import Path
import json
import unittest

from scripts.sqlite_test_support import build_resource


RESOURCE = (
    Path(__file__).resolve().parents[2]
    / "examples/ui-vega/.datapath/resources/personal_budget"
)


class PersonalBudgetBrowserTest(unittest.TestCase):
    def test_catalog_lists_both_relations_and_distinguishes_violations(self):
        db = build_resource(self, RESOURCE)
        catalog = (
            "SELECT table_name, relation_type, row_count FROM browse_table "
            "WHERE kind = 'table' ORDER BY table_name"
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
