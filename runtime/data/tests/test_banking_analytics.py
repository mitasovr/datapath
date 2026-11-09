import json
import sqlite3
import unittest
from pathlib import Path

RESOURCE = Path(__file__).resolve().parents[3] / "examples/ui-vega/.datapath/resources/banking"


class BankingAnalyticsTest(unittest.TestCase):
    def test_movements_refunds_and_shared_groups_reconcile_per_currency(self):
        with sqlite3.connect(":memory:") as db:
            db.executescript("""
                CREATE TABLE transactions_tagged(
                    occurred_at, currency, value, transaction_type, provider_id,
                    merchant_rule_status, merchant, group_tag_ids);
                CREATE TABLE tags_current(tag_id, name);
                INSERT INTO tags_current VALUES ('fuel','Fuel'), ('travel','Travel'), ('none','Без категории');
            """)
            db.executemany("INSERT INTO transactions_tagged VALUES (?,?,?,?,?,?,?,?)", [
                ("2026-10-02", "EUR", -12, "POS Payment", "bank", "matched", "Shell", '["fuel","travel"]'),
                ("2026-10-05", "EUR", -4, "POS Payment", "bank", "matched", "Shell", '["fuel","travel"]'),
                ("2026-10-02", "EUR", -3, "Fee", "bank", "unmatched", "Raw descriptor", '[]'),
                ("2026-10-03", "EUR", 30, "Salary", "bank", "unmatched", None, '[]'),
                ("2026-10-04", "EUR", 2, "Refund", "bank", "unmatched", None, '[]'),
                ("2026-10-04", "EUR", 5, "Online payment", "bank", "unmatched", None, '[]'),
                ("2026-10-04", "EUR", 7, "Utility Bills", "bank", "unmatched", None, '[]'),
                ("2026-10-04", "EUR", 50, "Received bank transfer", "bank", "unmatched", None, '[]'),
                ("2026-10-04", "EUR", -8, "Outgoing bank transfer", "bank", "unmatched", None, '[]'),
                ("2026-10-04", "EUR", 100, "Internal Transfer", "bank", "unmatched", None, '[]'),
                ("2026-10-04", "EUR", -20, "Cash withdrawal", "bank", "unmatched", None, '[]'),
                ("2026-11-02", "USD", -7, "POS Payment", "bank", "unmatched", None, '["none"]'),
                ("2026-11-02", "EUR", -999, "Card payment", "acceptance-bank-a", "unmatched", None, '[]'),
            ])
            manifest = json.loads((RESOURCE / "index.json").read_text())
            view = next((v["file"] for v in manifest["storage"]["views"] if v["id"] == "analytics_breakdown"), None)
            self.assertIsNotNone(view)
            db.execute("CREATE VIEW transactions_analytics_context AS "
                       + (RESOURCE / "storage/transactions-analytics-context.sql").read_text())
            fuel_context = db.execute("""
                SELECT analytics_day, analytics_month, analytics_merchant, analytics_flow,
                       analytics_categories
                FROM transactions_analytics_context WHERE merchant = 'Shell' ORDER BY occurred_at
            """).fetchall()
            self.assertEqual(fuel_context[0][:4], ("2026-10-02", "2026-10", "Shell", "Расходы"))
            self.assertEqual(set(json.loads(fuel_context[0][4])), {"Fuel", "Travel"})
            db.execute("CREATE VIEW analytics_breakdown AS " + (RESOURCE / view).read_text())
            rows = db.execute("""
                SELECT month, currency, flow, category, merchant, sum(amount)
                FROM analytics_breakdown GROUP BY 1,2,3,4,5 ORDER BY 1,2,3,4,5
            """).fetchall()
            shell_groups = db.execute("""
                SELECT day, category, category_amount FROM analytics_breakdown
                WHERE merchant = 'Shell' ORDER BY day, category
            """).fetchall()
        self.assertEqual(shell_groups, [("2026-10-02", "Fuel", 12), ("2026-10-02", "Travel", 12),
                                        ("2026-10-05", "Fuel", 4), ("2026-10-05", "Travel", 4)])
        self.assertEqual(rows, sorted([
            ("2026-10", "EUR", "Расходы", "Fuel", "Shell", 8),
            ("2026-10", "EUR", "Расходы", "Travel", "Shell", 8),
            ("2026-10", "EUR", "Расходы", "Без категории", "Продавец не определён", 3),
            ("2026-10", "EUR", "Возвраты", "", "", 14),
            ("2026-10", "EUR", "Доходы", "", "", 80),
            ("2026-10", "EUR", "Движение средств", "Cash withdrawal", "", 20),
            ("2026-10", "EUR", "Движение средств", "Internal Transfer", "", 100),
            ("2026-10", "EUR", "Движение средств", "Outgoing bank transfer", "", 8),
            ("2026-11", "USD", "Расходы", "Без категории", "Продавец не определён", 7),
        ]))
