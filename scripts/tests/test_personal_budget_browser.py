from pathlib import Path
import json
import unittest

from scripts.sqlite_test_support import build_resource
from runtime.data.scripts.dbt_storage import deploy_resource


RESOURCE = (
    Path(__file__).resolve().parents[2]
    / "examples/ui-vega/.datapath/resources/personal_budget"
)


class PersonalBudgetBrowserTest(unittest.TestCase):
    def test_icard_holder_and_account_follow_statement_journal_structure(self):
        banking = RESOURCE / "dbt/models/banking"
        for block in ("holder", "account"):
            bank_model = banking / "icard" / f"icard_{block}.sql"
            self.assertTrue(bank_model.is_file(), bank_model)
            for kind, prefix in (("monthly_pdf", "icard_monthly_pdf"), ("transactions_xls", "icard_xls")):
                root = banking / "icard/statements" / kind
                model = f"{prefix}_{block}"
                self.assertIn(f"ref('{model}')", bank_model.read_text())
                self.assertIn("datapath_browse.to_journal(", (root / f"{model}.sql").read_text())
                self.assertTrue((root / "blocks" / block / f"{model}_rows.sql").is_file())

    def test_card_iban_edit_is_immediate_and_survives_replay(self):
        manifest = json.loads((RESOURCE / "index.json").read_text())
        self.assertIn("card_edit", [item["type"] for item in manifest["dataTypes"]])
        db = build_resource(self, RESOURCE)
        rows = [None] * 10 + [
            ["20.10.2026 14:35", "Payment", "*0034, Shop, -4.5 EUR", "", 4.5, "EUR", None, None],
        ]
        db.execute("INSERT INTO icard_uploaded_statements VALUES (?, ?, ?)", (
            "xls", "2026-10-25", json.dumps({"tables": [{"rows": rows}]}),
        ))
        db.commit()
        database = Path(db.execute("PRAGMA database_list").fetchone()[2])
        deploy_resource(RESOURCE, database, selector="card_field_events+")
        key = '["icard","0034"]'

        def edit(uuid, target, value, override="set"):
            db.execute("INSERT INTO card_edits VALUES (?, '2026-11-25', ?, 'iban', ?, ?)",
                       (uuid, target, value, override))

        self.assertEqual(db.execute("SELECT iban FROM card").fetchone(), (None,))
        edit("first", key, "BG00TEST123")
        self.assertEqual(db.execute("SELECT iban FROM card").fetchone(), ("BG00TEST123",))
        self.assertEqual(db.execute(
            "SELECT count(*) FROM browse_table WHERE table_name = 'card' "
            "AND kind = 'cell' AND column_name = 'iban' AND cell_value = 'BG00TEST123'"
        ).fetchone(), (1,))
        self.assertEqual(db.execute(
            "SELECT source, override FROM card_field_events WHERE field = 'iban'"
        ).fetchone(), ("card_edit", "set"))
        db.execute("SAVEPOINT invalid_card")
        edit("bad", "unknown", "BG00TEST123")
        self.assertEqual(db.execute("SELECT uuid FROM card_edit_violations").fetchall(), [("bad",)])
        db.execute("ROLLBACK TO invalid_card")
        db.execute("RELEASE invalid_card")
        self.assertEqual(db.execute(
            "SELECT count(*) FROM card_field_events WHERE unique_key = 'unknown'"
        ).fetchone(), (0,))
        db.commit()
        deploy_resource(RESOURCE, database, selector="card_field_events+")
        self.assertEqual(db.execute("SELECT iban FROM card").fetchone(), ("BG00TEST123",))
        self.assertEqual(db.execute(
            "SELECT count(*) FROM card_field_events WHERE field = 'iban'"
        ).fetchone(), (1,))
        edit("release", key, None, "release")
        self.assertEqual(db.execute("SELECT iban FROM card").fetchone(), (None,))

    def test_card_journal_keeps_normalized_statement_evidence(self):
        db = build_resource(self, RESOURCE)
        self.assertCountEqual(db.execute(
            "SELECT table_name, parent_table FROM browse_table WHERE kind = 'table' "
            "AND table_name IN ('card', 'card_field_events')"
        ).fetchall(), [("card", ""), ("card_field_events", "card")])
        rows = [None] * 10 + [
            ["20.10.2026 14:35", "Payment", f"*{card}, Shop, -4.5 EUR", "", 4.5, "EUR", None, None]
            for card in ("0034", "0034", "0007")
        ]
        db.execute("INSERT INTO icard_uploaded_statements VALUES (?, ?, ?)", (
            "xls", "2026-10-25", json.dumps({"tables": [{"rows": rows}]}),
        ))
        for upload, account_number, cards in (
            ("pdf1", "00111", ("0034", "0022")), ("pdf2", "00222", ("0022",)),
        ):
            db.execute("INSERT INTO icard_monthly_pdf_uploads VALUES (?, '2026-11-25')", (upload,))
            db.execute("INSERT INTO icard_monthly_pdf_blocks VALUES (?, 'account', ?)", (
                upload, json.dumps([
                    {"label": "Account number:", "lines": [account_number]},
                    {"label": "IBAN:", "lines": ["BG00TEST" + account_number]},
                ]),
            ))
            db.execute("INSERT INTO icard_monthly_pdf_blocks VALUES (?, 'transactions', ?)", (
                upload, json.dumps([
                    {"date": "20.10.2026", "time": "14:35", "type": "Payment",
                     "description": f"*{card}, Shop, -4.5 EUR", "debit": "4.50 EUR", "credit": "0.00 EUR"}
                    for card in cards
                ]),
            ))
        db.execute(
            "INSERT INTO card_field_events (event_id, field, value_json) "
            "VALUES ('legacy-account-key', 'account_key', '\"obsolete\"')"
        )
        db.commit()
        database = Path(db.execute("PRAGMA database_list").fetchone()[2])
        for _ in range(2):
            deploy_resource(RESOURCE, database, selector="icard_monthly_pdf_account+ card_field_events+")
        uids = dict(db.execute("SELECT iban, account_uid FROM account"))
        self.assertCountEqual(db.execute(
            "SELECT unique_key, bank, card_reference, iban, account_number, account_uid FROM card"
        ).fetchall(), [
            ('["icard","0034"]', "icard", "0034", "BG00TEST00111", "00111", uids["BG00TEST00111"]),
            ('["icard","0007"]', "icard", "0007", None, None, None),
            ('["icard","0022"]', "icard", "0022", "BG00TEST00222", "00222", uids["BG00TEST00222"]),
        ])
        self.assertCountEqual(db.execute(
            "SELECT upload_id, created_at, json_extract(value_json, '$') "
            "FROM card_field_events WHERE field = 'card_reference'"
        ).fetchall(), [
            ("xls", "2026-10-25", "0034"), ("xls", "2026-10-25", "0007"),
            ("pdf1", "2026-11-25", "0034"), ("pdf1", "2026-11-25", "0022"),
            ("pdf2", "2026-11-25", "0022"),
        ])
        self.assertEqual(db.execute(
            "SELECT count(*), count(DISTINCT event_id) FROM card_field_events"
        ).fetchone(), (16, 16))
        db.execute(
            "INSERT INTO card_edits VALUES ('override', '2026-11-25', ?, 'iban', 'OTHER', 'set')",
            ('["icard","0034"]',),
        )
        self.assertEqual(db.execute("SELECT iban FROM card WHERE card_reference = '0034'").fetchone(), ("OTHER",))
        db.execute(
            "INSERT INTO card_edits VALUES ('release', '2026-11-25', ?, 'iban', NULL, 'release')",
            ('["icard","0034"]',),
        )
        self.assertEqual(db.execute(
            "SELECT iban, account_uid FROM card WHERE card_reference = '0034'"
        ).fetchone(), ("BG00TEST00111", uids["BG00TEST00111"]))

    def test_account_comment_edits_are_visible_and_survive_replay(self):
        manifest = json.loads((RESOURCE / "index.json").read_text())
        self.assertIn("account_edit", [item["type"] for item in manifest["dataTypes"]])
        db = build_resource(self, RESOURCE)
        db.execute("INSERT INTO icard_monthly_pdf_uploads VALUES ('pdf', '2026-10-24')")
        db.execute("INSERT INTO icard_monthly_pdf_blocks VALUES ('pdf', 'account', ?)", (
            json.dumps([{"label": "IBAN:", "lines": ["BG00TEST123"]}]),
        ))
        db.commit()
        database = Path(db.execute("PRAGMA database_list").fetchone()[2])
        deploy_resource(RESOURCE, database, selector="icard_xls_account+ icard_monthly_pdf_account+")
        key = '["icard","iban","BG00TEST123"]'
        self.assertEqual(db.execute("SELECT comment FROM account").fetchone(), (None,))
        db.execute(
            "INSERT INTO account_edits VALUES ('comment', '2026-11-25', ?, 'comment', ?, 'set')",
            (key, "main account for cards"),
        )
        self.assertEqual(db.execute("SELECT comment FROM account").fetchone(), ("main account for cards",))
        self.assertEqual(db.execute(
            "SELECT count(*) FROM browse_table WHERE table_name = 'account' "
            "AND kind = 'cell' AND column_name = 'comment' AND cell_value = 'main account for cards'"
        ).fetchone(), (1,))
        self.assertEqual(db.execute(
            "SELECT source, override FROM account_field_events WHERE field = 'comment'"
        ).fetchone(), ("account_edit", "set"))
        db.execute("SAVEPOINT invalid_account_edit")
        db.execute(
            "INSERT INTO account_edits VALUES ('bad', '2026-11-25', 'unknown', 'comment', 'invalid', 'set')"
        )
        self.assertEqual(db.execute("SELECT uuid FROM account_edit_violations").fetchall(), [("bad",)])
        db.execute("ROLLBACK TO invalid_account_edit")
        db.execute("RELEASE invalid_account_edit")
        self.assertEqual(db.execute(
            "SELECT count(*) FROM account_field_events WHERE unique_key = 'unknown'"
        ).fetchone(), (0,))
        db.commit()
        deploy_resource(RESOURCE, database, selector="icard_xls_account+ icard_monthly_pdf_account+")
        self.assertEqual(db.execute("SELECT comment FROM account").fetchone(), ("main account for cards",))
        db.execute(
            "INSERT INTO account_edits VALUES ('release', '2026-11-25', ?, 'comment', NULL, 'release')",
            (key,),
        )
        self.assertEqual(db.execute("SELECT comment FROM account").fetchone(), (None,))

    def test_account_journal_keeps_optional_statement_holder_name(self):
        db = build_resource(self, RESOURCE)
        self.assertCountEqual(db.execute(
            "SELECT table_name FROM browse_table WHERE kind = 'table' "
            "AND table_name IN ('account', 'account_field_events')"
        ).fetchall(), [
            ("account",), ("account_field_events",),
        ])
        for upload_id, name, iban in (
            ("xls1", "Canonical Holder", None),
            ("xls2", "Alternate Holder", "BG00 TEST123"),
        ):
            rows = [None] * 4 + [["Account holder", name]]
            if iban:
                rows.append(None)
                rows.append(["IBAN", iban])
            db.execute("INSERT INTO icard_uploaded_statements VALUES (?, ?, ?)", (
                upload_id, "2026-10-24", json.dumps({"tables": [{"rows": rows}]}),
            ))
        for upload_id, name, iban in (
            ("pdf1", "Example  Holder", "BG00TEST123"),
            ("pdf2", None, "BG00TEST456"),
        ):
            db.execute("INSERT INTO icard_monthly_pdf_uploads VALUES (?, ?)", (upload_id, "2026-11-25"))
            db.execute("INSERT INTO icard_monthly_pdf_blocks VALUES (?, 'account', ?)", (
                upload_id, json.dumps([{"label": "IBAN:", "lines": [iban]},
                                       {"label": "Account currency:", "lines": ["EUR"]}]),
            ))
            if name:
                db.execute("INSERT INTO icard_monthly_pdf_blocks VALUES (?, 'holder', ?)", (
                    upload_id, json.dumps([{"label": "Name:", "lines": [name]}]),
                ))
        db.executemany(
            'INSERT INTO holder_edits (uuid, created_at, unique_key, field, value, "override") '
            "VALUES (?, '2026-11-30', ?, ?, ?, 'set')",
            [
                ("alias1", "EXAMPLE  HOLDER", "alias_for", "ALTERNATE HOLDER"),
                ("alias2", "ALTERNATE HOLDER", "alias_for", "CANONICAL HOLDER"),
                ("rename", "CANONICAL HOLDER", "name", "Updated Holder"),
            ],
        )
        db.commit()
        database = Path(db.execute("PRAGMA database_list").fetchone()[2])
        for _ in range(2):
            deploy_resource(RESOURCE, database, selector="icard_xls_account+ icard_monthly_pdf_account+")
        self.assertEqual(db.execute(
            "SELECT count(*) = count(DISTINCT event_id) FROM account_field_events"
        ).fetchone(), (1,))
        self.assertCountEqual(db.execute(
            "SELECT iban, currency, holder_name FROM account"
        ).fetchall(), [
            ("BG00TEST123", "EUR", "Example  Holder"),
            ("BG00TEST456", "EUR", None),
        ])
        self.assertEqual(
            {column[1] for column in db.execute("PRAGMA table_info(account)")},
            {"unique_key", "bank", "name", "account_number", "iban", "currency", "holder_name", "comment", "account_uid"},
        )
        self.assertCountEqual(db.execute(
            "SELECT upload_id, created_at, json_extract(value_json, '$') "
            "FROM account_field_events WHERE field = 'holder_name'"
        ).fetchall(), [
            ("xls2", "2026-10-24", "Alternate Holder"),
            ("pdf1", "2026-11-25", "Example  Holder"),
        ])
        self.assertEqual(db.execute(
            "SELECT count(*) FROM account_field_events WHERE field = 'observed_holder_key'"
        ).fetchone(), (0,))

    def test_holder_user_edits_override_imports_and_validate_aliases(self):
        manifest = json.loads((RESOURCE / "index.json").read_text())
        self.assertIn("holder_edit", [item["type"] for item in manifest.get("dataTypes", [])])
        db = build_resource(self, RESOURCE)

        def upload(upload_id, name, created_at):
            rows = [None] * 4 + [["Account holder", name]]
            db.execute("INSERT INTO icard_uploaded_statements VALUES (?, ?, ?)", (
                upload_id, created_at, json.dumps({"tables": [{"rows": rows}]}),
            ))

        def edit(event_id, key, field, value, override="set"):
            db.execute(
                'INSERT INTO holder_edits (uuid, created_at, unique_key, field, value, "override") '
                "VALUES (?, '2026-10-25T00:00:00.000Z', ?, ?, ?, ?)",
                (event_id, key, field, value, override),
            )

        upload("xls1", "Example  Holder", "2026-10-24")
        upload("xls2", "Example Holder", "2026-10-24")
        edit("name", "EXAMPLE  HOLDER", "name", "Edited Holder")
        edit("alias", "EXAMPLE  HOLDER", "alias_for", "EXAMPLE HOLDER")
        upload("xls3", "EXAMPLE  HOLDER", "2026-11-25")
        db.commit()
        database = Path(db.execute("PRAGMA database_list").fetchone()[2])
        deploy_resource(RESOURCE, database, selector="icard_xls_holder")
        journal_columns = [
            field[0] for field in db.execute("SELECT * FROM holder_field_events").description
        ]
        self.assertIn("created_at", journal_columns)
        self.assertNotIn("uploaded_at", journal_columns)
        self.assertEqual(db.execute(
            "SELECT count(*) FROM holder_field_events WHERE created_at IS NULL"
        ).fetchone(), (0,))
        self.assertEqual(db.execute(
            "SELECT created_at FROM holder_field_events WHERE event_id = json_array('holder_edit', 'alias')"
        ).fetchone(), ("2026-10-25T00:00:00.000Z",))
        self.assertEqual(db.execute(
            "SELECT name, alias_for, uploaded_at FROM holder WHERE unique_key = 'EXAMPLE  HOLDER'"
        ).fetchone(), ("Edited Holder", "EXAMPLE HOLDER", "2026-11-25"))
        self.assertEqual(db.execute(
            "SELECT uuid FROM holder_edit_violations"
        ).fetchall(), [])

        edit("cycle", "EXAMPLE HOLDER", "alias_for", "EXAMPLE  HOLDER")
        edit("missing", "EXAMPLE HOLDER", "alias_for", "MISSING")
        self.assertEqual(
            {row[0] for row in db.execute("SELECT uuid FROM holder_edit_violations")},
            {"missing"},
        )
        db.execute("DELETE FROM holder_edits WHERE uuid = 'missing'")
        self.assertIn(("cycle",), db.execute("SELECT uuid FROM holder_edit_violations").fetchall())
        db.execute("DELETE FROM holder_edits WHERE uuid = 'cycle'")
        edit("release", "EXAMPLE  HOLDER", "name", None, "release")
        self.assertEqual(db.execute(
            "SELECT name, alias_for FROM holder WHERE unique_key = 'EXAMPLE  HOLDER'"
        ).fetchone(), ("EXAMPLE  HOLDER", "EXAMPLE HOLDER"))

    def test_holder_journal_preserves_source_names_and_upload_dates(self):
        db = build_resource(self, RESOURCE)
        self.assertEqual(db.execute(
            "SELECT table_name FROM browse_table WHERE kind = 'table' "
            "AND table_name IN ('holder', 'holder_field_events', "
            "'icard_xls_holder', 'icard_monthly_pdf_holder') "
            "ORDER BY table_name"
        ).fetchall(), [
            ("holder",), ("holder_field_events",),
            ("icard_monthly_pdf_holder",), ("icard_xls_holder",),
        ])
        for upload_id, name, date in (
            ("xls1", "Иван Петров", "2026-10-25"),
            ("xls2", "Ivan Petrov", "2026-10-26"),
            ("xls3", "Иван Петров", "2026-10-25"),
            ("blank", "  ", "2026-10-27"),
        ):
            rows = [None] * 4 + [["Титуляр на сметката", name]]
            db.execute("INSERT INTO icard_uploaded_statements VALUES (?, ?, ?)", (
                upload_id, date, json.dumps({"tables": [{"rows": rows}]}),
            ))
        db.execute("INSERT INTO icard_monthly_pdf_uploads VALUES (?, ?)", ("pdf1", "2026-11-25"))
        db.execute("INSERT INTO icard_monthly_pdf_blocks VALUES (?, ?, ?)", (
            "pdf1", "holder", json.dumps([{"label": "Name:", "lines": ["иван", "Петров"]}]),
        ))
        db.commit()
        database = Path(db.execute("PRAGMA database_list").fetchone()[2])
        deploy_resource(RESOURCE, database, selector="icard_xls_holder icard_monthly_pdf_holder")
        self.assertCountEqual(db.execute(
            "SELECT unique_key, name, alias_for, uploaded_at FROM holder"
        ).fetchall(), [
            ("ИВАН ПЕТРОВ", "иван Петров", None, "2026-11-25"),
            ("IVAN PETROV", "Ivan Petrov", None, "2026-10-26"),
        ])
        self.assertCountEqual(db.execute(
            "SELECT upload_id, created_at, json_extract(value_json, '$') "
            "FROM holder_field_events WHERE unique_key = 'ИВАН ПЕТРОВ' AND field = 'name'"
        ).fetchall(), [
            ("xls1", "2026-10-25", "Иван Петров"), ("xls3", "2026-10-25", "Иван Петров"),
            ("pdf1", "2026-11-25", "иван Петров"),
        ])
        self.assertEqual(db.execute(
            "SELECT count(*), count(DISTINCT event_id) FROM holder_field_events"
        ).fetchone(), (12, 12))
        self.assertCountEqual(db.execute(
            "SELECT upload_id, created_at, count(*) FROM holder_field_events "
            "GROUP BY upload_id, created_at"
        ).fetchall(), [
            ("xls1", "2026-10-25", 3), ("xls2", "2026-10-26", 3),
            ("xls3", "2026-10-25", 3), ("pdf1", "2026-11-25", 3),
        ])

    def test_catalog_groups_icard_sources_under_transactions(self):
        db = build_resource(self, RESOURCE)
        expected = {
            "transactions": "",
            "holder": "",
            "holder_field_events": "holder",
            "holder_edits": "holder_field_events",
            "account": "",
            "account_field_events": "account",
            "account_edits": "account_field_events",
            "card": "",
            "card_field_events": "card",
            "card_edits": "card_field_events",
            "icard_xls_holder": "holder_field_events",
            "icard_monthly_pdf_holder": "holder_field_events",
            "icard_transactions": "transactions",
            "icard_uploaded_statements": "icard_transactions",
            "icard_xls_account_rows": "icard_uploaded_statements",
            "icard_xls_holder_rows": "icard_uploaded_statements",
            "icard_xls_unpacked_transactions": "icard_uploaded_statements",
            "icard_xls_transactions": "icard_xls_unpacked_transactions",
            "icard_upload_transaction_events": "icard_xls_transactions",
            "icard_monthly_pdf_jobs": "icard_transactions",
            "pdf_extraction_events": "icard_monthly_pdf_jobs",
            "icard_monthly_pdf_blocks": "pdf_extraction_events",
            "icard_monthly_pdf_account_rows": "icard_monthly_pdf_blocks",
            "icard_monthly_pdf_holder_rows": "icard_monthly_pdf_blocks",
        }
        records = db.execute(
            "SELECT table_name, parent_table FROM browse_table WHERE kind = 'table'"
        ).fetchall()
        self.assertCountEqual(records, expected.items())

    def test_catalog_publishes_raw_statement_details(self):
        db = build_resource(self, RESOURCE)
        catalog = (
            "SELECT table_name, row_count FROM browse_table WHERE kind = 'table' "
            "AND table_name IN ('icard_xls_holder_rows', 'icard_xls_account_rows', "
            "'icard_monthly_pdf_holder_rows', 'icard_monthly_pdf_account_rows') ORDER BY table_name"
        )
        self.assertEqual(db.execute(catalog).fetchall(), [
            ("icard_monthly_pdf_account_rows", 0), ("icard_monthly_pdf_holder_rows", 0),
            ("icard_xls_account_rows", 0), ("icard_xls_holder_rows", 0),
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
            ("icard_monthly_pdf_account_rows", 1), ("icard_monthly_pdf_holder_rows", 2),
            ("icard_xls_account_rows", 0), ("icard_xls_holder_rows", 4),
        ])
        self.assertEqual(db.execute(
            "SELECT source_row, label, value, typeof(value) FROM icard_xls_holder_rows "
            "WHERE upload_id = 'xls1' ORDER BY source_row"
        ).fetchall(), [
            (5, "Титуляр на сметката", "Example Holder", "text"),
            (6, "Клиентски номер", 12345678901.0, "real"),
        ])
        self.assertEqual(db.execute(
            "SELECT source_row, label, lines FROM icard_monthly_pdf_holder_rows ORDER BY source_row"
        ).fetchall(), [
            (1, "Name:", '["Example Holder"]'),
            (2, "Address:", '["First line","Second line"]'),
        ])
        self.assertEqual(db.execute(
            "SELECT count(DISTINCT row_key) FROM browse_table "
            "WHERE kind = 'cell' AND table_name = 'icard_xls_holder_rows'"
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
        debit_usd = ["20.10.2026 14:35", "Payment", "*0034, USD store, -4.5 USD", "", 4.5, "USD", None, None]
        for upload, date, rows in (
            ("first", "2026-10-25", [payment, payment, credit, debit_usd]),
            ("second", "2026-10-26", [payment[:2] + ["New store"] + payment[3:]]),
        ):
            header = [None] * 10
            header[4] = ["Account holder", f"Holder {upload}"]
            statement = {"tables": [{"rows": header + rows}]}
            db.execute("INSERT INTO icard_uploaded_statements VALUES (?, ?, ?)",
                       (upload, date, json.dumps(statement)))
        db.execute("INSERT INTO icard_monthly_pdf_uploads VALUES (?, ?)",
                   ("pdf", "2026-10-24"))
        db.executemany("INSERT INTO icard_monthly_pdf_blocks VALUES ('pdf', ?, ?)", [
            ("holder", json.dumps([{"label": "Name:", "lines": ["PDF Holder"]}])),
            ("account", json.dumps([
                {"label": "IBAN:", "lines": ["BG00TEST123"]},
                {"label": "Account number:", "lines": ["00123"]},
            ])),
        ])
        db.execute("INSERT INTO icard_monthly_pdf_blocks VALUES (?, ?, ?)", (
            "pdf", "transactions", json.dumps([{
                "date": "20.10.2026", "time": "14:35", "type": "Payment",
                "description": "PDF store", "debit": "4.50 EUR", "credit": "0.00 EUR",
                "orderedVia": "Card",
            }]),
        ))

        db.commit()
        database = Path(db.execute("PRAGMA database_list").fetchone()[2])
        deploy_resource(RESOURCE, database, selector="icard_xls_transactions icard_monthly_pdf_transactions")
        deploy_resource(RESOURCE, database, selector="icard_monthly_pdf_account+")
        uid, = db.execute("SELECT account_uid FROM account WHERE iban = 'BG00TEST123'").fetchone()
        self.assertTrue(uid)
        self.assertEqual(db.execute(
            "SELECT account_uid FROM transactions WHERE description = 'New store'"
        ).fetchone(), (uid,))
        self.assertEqual(db.execute(
            "SELECT account_uid FROM transactions WHERE description = 'Credit'"
        ).fetchone(), (None,))
        db.execute(
            "INSERT INTO card (unique_key, bank, card_reference, iban) VALUES (?, 'icard', '0034', 'BG00TEST123')",
            ('["icard","0034"]',),
        )
        self.assertEqual(db.execute(
            "SELECT account_uid FROM transactions WHERE card_reference = '0034'"
        ).fetchone(), (uid,))
        db.execute("UPDATE card SET iban = NULL, account_number = '00123' WHERE card_reference = '0034'")
        self.assertEqual(db.execute(
            "SELECT account_uid FROM transactions WHERE card_reference = '0034'"
        ).fetchone(), (uid,))
        db.commit()
        deploy_resource(RESOURCE, database, selector="account_identities account")
        self.assertEqual(db.execute("SELECT account_uid FROM account").fetchone(), (uid,))
        for relation, expected in (
            ("icard_xls_transactions", 5),
            ("icard_monthly_pdf_transactions", 1),
        ):
            self.assertEqual(db.execute(
                f"SELECT count(*) FROM {relation} WHERE field = 'holder_name'"
            ).fetchone(), (expected,))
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
                    ("-4.5", "USD", 1, debit_usd[2]),
                )
            ],
        )
        self.assertEqual(db.execute(catalog).fetchall(), [(4,)])
        self.assertCountEqual(db.execute(
            "SELECT upload_id, field, json_extract(value_json, '$') FROM icard_transactions "
            "WHERE field IN ('holder_name', 'iban', 'account_number')"
        ).fetchall(), [
            *(("first", "holder_name", "Holder first") for _ in range(4)),
            ("second", "holder_name", "Holder second"),
            ("pdf", "holder_name", "PDF Holder"), ("pdf", "iban", "BG00TEST123"),
            ("pdf", "account_number", "00123"),
        ])
        self.assertEqual(db.execute(
            "SELECT holder_name, iban, account_number FROM transactions WHERE description = 'New store'"
        ).fetchone(), ("Holder second", "BG00TEST123", "00123"))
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

    def test_catalog_publishes_icard_transaction_models(self):
        db = build_resource(self, RESOURCE)
        views = [
            "icard_transactions",
            "icard_xls_transactions",
            "icard_xls_unpacked_transactions",
        ]
        self.assertEqual(
            db.execute(
                "SELECT table_name, row_count FROM browse_table "
                "WHERE kind = 'table' AND table_name IN (?, ?, ?) "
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
        db.commit()
        database = Path(db.execute("PRAGMA database_list").fetchone()[2])
        deploy_resource(RESOURCE, database, selector="icard_xls_transactions")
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
        self.assertCountEqual([item["type"] for item in manifest["dataTypes"]],
                              ["holder_edit", "account_edit", "card_edit"])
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
