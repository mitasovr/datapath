from pathlib import Path
import json
import unittest

from scripts.sqlite_test_support import build_resource


RESOURCE = (
    Path(__file__).resolve().parents[2]
    / "examples/ui-vega/.datapath/resources/personal_budget"
)


class PersonalBudgetBrowserTest(unittest.TestCase):
    def test_catalog_groups_icard_sources_under_transactions(self):
        db = build_resource(self, RESOURCE)
        expected = {
            "transactions": "",
            "icard_transactions": "transactions",
            "icard_uploaded_statements": "icard_transactions",
            "icard_xls_account": "icard_uploaded_statements",
            "icard_xls_holder": "icard_uploaded_statements",
            "icard_xls_unpacked_transactions": "icard_uploaded_statements",
            "icard_xls_transaction_field_events": "icard_xls_unpacked_transactions",
            "icard_upload_transaction_events": "icard_xls_transaction_field_events",
            "icard_monthly_pdf_jobs": "icard_transactions",
            "pdf_extraction_events": "icard_monthly_pdf_jobs",
            "icard_monthly_pdf_blocks": "pdf_extraction_events",
            "icard_monthly_pdf_account": "icard_monthly_pdf_blocks",
            "icard_monthly_pdf_holder": "icard_monthly_pdf_blocks",
        }
        records = db.execute(
            "SELECT table_name, parent_table FROM browse_table WHERE kind = 'table'"
        ).fetchall()
        self.assertCountEqual(records, expected.items())

    def test_catalog_publishes_raw_statement_details(self):
        db = build_resource(self, RESOURCE)
        catalog = (
            "SELECT table_name, row_count FROM browse_table WHERE kind = 'table' "
            "AND table_name IN ('icard_xls_holder', 'icard_xls_account', "
            "'icard_monthly_pdf_holder', 'icard_monthly_pdf_account') ORDER BY table_name"
        )
        self.assertEqual(db.execute(catalog).fetchall(), [
            ("icard_monthly_pdf_account", 0), ("icard_monthly_pdf_holder", 0),
            ("icard_xls_account", 0), ("icard_xls_holder", 0),
        ])
        rows = [None] * 4 + [["Титуляр на сметката", "Example Holder"],
                             ["Клиентски номер", 12345678901.0]]
        db.executemany("INSERT INTO icard_uploaded_statements VALUES (?, ?, ?)", [
            (upload, "2026-10-25", json.dumps({"tables": [{"rows": rows}]}))
            for upload in ("xls1", "xls2")
        ])
        db.executemany("INSERT INTO icard_monthly_pdf_blocks VALUES (?, ?, ?)", [
            ("pdf1", "holder", json.dumps([
                {"label": "Name:", "lines": ["Example Holder"]},
                {"label": "Address:", "lines": ["First line", "Second line"]},
            ])),
            ("pdf1", "account", json.dumps([{"label": "Account name:", "lines": ["EUR Account"]}])),
            ("pdf1", "summary", json.dumps([{"label": "Opening balance:", "lines": ["0 EUR"]}])),
        ])
        self.assertEqual(db.execute(catalog).fetchall(), [
            ("icard_monthly_pdf_account", 1), ("icard_monthly_pdf_holder", 2),
            ("icard_xls_account", 0), ("icard_xls_holder", 4),
        ])
        self.assertEqual(db.execute(
            "SELECT source_row, label, value, typeof(value) FROM icard_xls_holder "
            "WHERE upload_id = 'xls1' ORDER BY source_row"
        ).fetchall(), [
            (5, "Титуляр на сметката", "Example Holder", "text"),
            (6, "Клиентски номер", 12345678901.0, "real"),
        ])
        self.assertEqual(db.execute(
            "SELECT source_row, label, lines FROM icard_monthly_pdf_holder ORDER BY source_row"
        ).fetchall(), [
            (1, "Name:", '["Example Holder"]'),
            (2, "Address:", '["First line","Second line"]'),
        ])
        self.assertEqual(db.execute(
            "SELECT count(DISTINCT row_key) FROM browse_table "
            "WHERE kind = 'cell' AND table_name = 'icard_xls_holder'"
        ).fetchone(), (4,))

    def test_transactions_publishes_current_bank_transactions(self):
        db = build_resource(self, RESOURCE)
        catalog = (
            "SELECT row_count FROM browse_table "
            "WHERE kind = 'table' AND table_name = 'transactions'"
        )
        self.assertEqual(db.execute(catalog).fetchall(), [(0,)])
        self.assertEqual(
            [column[0] for column in db.execute("SELECT * FROM transactions").description][:3],
            ["unique_key", "bank", "unique_id"],
        )

        payment = ["20.10.2026 14:35", "Payment", "Old store", "", 4.5, "EUR", None, None]
        credit = ["20.10.2026 14:35", "Credit", "Credit", "", None, None, 4.5, "EUR"]
        debit_usd = ["20.10.2026 14:35", "Payment", "USD store", "", 4.5, "USD", None, None]
        for upload, date, rows in (
            ("first", "2026-10-25", [payment, payment, credit, debit_usd]),
            ("second", "2026-10-26", [payment[:2] + ["New store"] + payment[3:]]),
        ):
            statement = {"tables": [{"rows": [None] * 10 + rows}]}
            db.execute("INSERT INTO icard_uploaded_statements VALUES (?, ?, ?)",
                       (upload, date, json.dumps(statement)))
        db.execute("INSERT INTO icard_monthly_pdf_uploads VALUES (?, ?)",
                   ("pdf", "2026-10-24"))
        db.execute("INSERT INTO icard_monthly_pdf_blocks VALUES (?, ?, ?)", (
            "pdf", "transactions", json.dumps([{
                "date": "20.10.2026", "time": "14:35", "type": "Payment",
                "description": "PDF store", "debit": "4.50 EUR", "credit": "0.00 EUR",
                "orderedVia": "Card",
            }]),
        ))

        self.assertCountEqual(
            db.execute(
                "SELECT bank, unique_id, transaction_date, amount, currency, description "
                "FROM transactions"
            ).fetchall(),
            [
                ("icard", f"2026-10-20T14:35|{amount}|{currency}|{occurrence}",
                 "2026-10-20T14:35", amount, currency, description)
                for amount, currency, occurrence, description in (
                    ("-4.5", "EUR", 1, "New store"),
                    ("-4.5", "EUR", 2, "Old store"),
                    ("4.5", "EUR", 1, "Credit"),
                    ("-4.5", "USD", 1, "USD store"),
                )
            ],
        )
        self.assertEqual(db.execute(catalog).fetchall(), [(4,)])
        self.assertEqual(db.execute(
            "SELECT count(*) FROM transactions "
            "WHERE unique_key = json_array(bank, unique_id)"
        ).fetchone(), (4,))
        self.assertEqual(db.execute(
            "SELECT count(*) FROM transaction_field_events "
            "WHERE unique_key_field <> json_array(unique_key, field)"
        ).fetchone(), (0,))
        self.assertEqual(db.execute(
            "SELECT ordered_via FROM transactions WHERE description = 'New store'"
        ).fetchone(), ("Card",))
        self.assertEqual(db.execute(
            "SELECT count(DISTINCT row_key) FROM browse_table "
            "WHERE kind = 'cell' AND table_name = 'transactions'"
        ).fetchone(), (4,))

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
                "WHERE kind = 'table' AND relation_type = 'view' AND table_name IN (?, ?, ?) "
                "ORDER BY table_name",
                views,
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
