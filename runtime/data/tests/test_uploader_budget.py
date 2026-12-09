import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from runtime.data.scripts.dbt_storage import dbt_executable, deploy_resource
from runtime.data.scripts.resource_events import poll


RESOURCES = Path(__file__).resolve().parents[3] / "examples/ui-vega/.datapath/resources"


@unittest.skipUnless(dbt_executable(), "requires dbt-sqlite")
class UploaderBudgetTest(unittest.TestCase):
    def test_imports_history_and_new_files_without_duplicates(self):
        with tempfile.TemporaryDirectory() as directory:
            uploader = Path(directory) / "uploads.sqlite"
            budget = Path(directory) / "budget.sqlite"
            deploy_resource(RESOURCES / "uploader", uploader)
            blank = [None] * 8
            rows = [
                ["Transactions", *blank[1:]], blank, blank, ["Client details", *blank[1:]],
                ["Account holder", "Example", *blank[2:]], ["Client number", 123, *blank[2:]],
                blank, ["Transaction date: 2026-10-01 00:00 - 2026-10-31 00:00,", *blank[1:]],
                ["Transaction date", "Type", "Description", "Details", "Debit", None, "Credit", None],
                [None, None, None, None, "Amount", "Currency", "Amount", "Currency"],
                ["20.10.2026 14:35", "Payment", "Example",
                 " \tCAPOS1234567ABCD , details", 4.5, "EUR", None, None],
                ["20.10.2026 14:36", "Fee", "Example", "MTBTS123456ABCD, fee", 2, "EUR", None, None],
                ["20.10.2026 14:37", "Utility Bills", "Example",
                 "-5.00 EUR, CAPOS1234567ABCD", 5, "EUR", None, None],
                ["20.10.2026 14:38", "Payment", "Example", "NEWPAY1234YZ, note", 1, "EUR", None, None],
                ["20.10.2026 14:39", "Payment", "Example", "CAPOSABC, note", 1, "EUR", None, None],
                ["20.10.2026 14:40", "Payment", "Example", "capos1234567abcd, note", 1, "EUR", None, None],
                ["20.10.2026 14:41", "Payment", "Example", "CAPOS1234567ABC-, note", 1, "EUR", None, None],
                ["20.10.2026 14:42", "Utility Bills", "Example",
                 "ELECBL1234567ABC, Provider, -1.00 EUR, 1.00 EUR", 1, "EUR", None, None],
                ["20.10.2026 14:43", "Utility Bills", "Example",
                 "CAPOS1234567ABCD, Provider, invalid, 1.00 EUR", 1, "EUR", None, None],
                ["20.10.2026 14:44", "Payment", "Example", "CAPOS1234567ABCD", 1, "EUR", None, None],
            ]
            def upload(key, sheet_rows):
                file = {"meta": {"sha256": key * 64, "fileName": "statement.xls"},
                        "tables": [{"name": "Worksheet", "kind": "worksheet", "visibility": "visible",
                                    "origin": [0, 0], "formulas": [], "rows": sheet_rows}]}
                with closing(sqlite3.connect(uploader)) as db, db:
                    db.execute("INSERT INTO uploaded_files VALUES (?, ?, ?)",
                               (key, "2026-10-25", json.dumps(file)))

            upload("a", rows)
            upload("b", [*rows[:5], ["Client number", 123.0, *blank[2:]], *rows[6:]])
            upload("c", [["unrelated"]])
            upload("d", [*rows[:-1], ["31.02.2026 14:35", *rows[-1][1:]]])
            upload("e", [*rows[:5], ["Client number", 123.5, *blank[2:]], *rows[6:]])
            upload("f", [*rows[:5], ["Client number", 0.0, *blank[2:]], *rows[6:]])
            bulgarian_rows = [
                *rows[:3],
                ["Детайли за клиента", *blank[1:]],
                ["Титуляр на сметката", "Пример", *blank[2:]],
                ["Клиентски номер", 123.0, *blank[2:]],
                blank,
                ["Дата на трансакцията: 01.10.2026 00:00 - 31.10.2026 00:00,", *blank[1:]],
                ["Дата на трансакцията", "Вид", "Описание", "Детайли", "Дебит", None, "Кредит", None],
                [None, None, None, None, "Сума", "Валута", "Сума", "Валута"],
                rows[-1],
            ]
            upload("1", bulgarian_rows)
            upload("2", [*bulgarian_rows[:9], *rows[9:]])
            deploy_resource(RESOURCES / "personal_budget", budget, attachments={"uploader": uploader})
            with closing(sqlite3.connect(budget)) as db:
                self.assertEqual(db.execute("select count(*) from icard_uploaded_statements").fetchone(), (0,))
            for _ in range(2):
                deploy_resource(RESOURCES / "personal_budget", budget, attachments={"uploader": uploader},
                                selector="tag:upload+", variables={"unique_key": "b" * 64})
            with closing(sqlite3.connect(budget)) as db:
                self.assertEqual(db.execute("select uuid from icard_uploaded_statements order by uuid").fetchall(),
                                 [("1" * 64,), ("a" * 64,), ("b" * 64,)])
                self.assertEqual(db.execute("select count(distinct upload_id) from icard_upload_transaction_events")
                                 .fetchone(), (3,))
                expected = [(11, "CAPOS1234567ABCD"), (12, "MTBTS123456ABCD"),
                            (14, "NEWPAY1234YZ"), (18, "ELECBL1234567ABC")]
                self.assertEqual(db.execute("""
                    SELECT count(*) FROM icard_transactions WHERE upload_id=? AND field='amount'
                """, ("a" * 64,)).fetchone(), (10,))
                for relation in ("icard_xls_transaction_field_events",
                                 "icard_upload_transaction_events", "icard_transactions"):
                    self.assertEqual(db.execute(f"""
                        SELECT source_row, json_extract(value_json, '$')
                        FROM {relation}
                        WHERE upload_id=? AND field='source_unique_key'
                        ORDER BY source_row
                    """, ("a" * 64,)).fetchall(), expected)
            with closing(sqlite3.connect(budget)) as db, db:
                db.execute("delete from icard_upload_transaction_events where field='source_unique_key'")
            for _ in range(2):
                deploy_resource(RESOURCES / "personal_budget", budget, attachments={"uploader": uploader})
            with closing(sqlite3.connect(budget)) as db:
                self.assertEqual(db.execute("""
                    SELECT source_row, json_extract(value_json, '$')
                    FROM icard_upload_transaction_events
                    WHERE upload_id=? AND field='source_unique_key'
                    ORDER BY source_row
                """, ("a" * 64,)).fetchall(), expected)

    def test_extracts_only_matching_pdf_and_keeps_multipage_blocks(self):
        extractor = RESOURCES.parents[3] / "runtime/rust/target/debug/datapath-extract"
        if not extractor.is_file():
            self.skipTest("build datapath-extract with cargo build -p datapath-extract")
        observations = []

        def observe(page, x, y, text):
            observations.append({
                "id": str(len(observations)), "source": "synthetic", "provider": {},
                "kind": "token", "page": page, "bbox": [x, y, x + 0.02, y + 0.009],
                "text": text,
            })

        observe(1, 0.06, 0.90, "© 2026 iCard: iCard AD")
        observe(1, 0.84, 0.04, "Statement")
        observe(1, 0.55, 0.14, "01 Oct 2026 - 31 Oct 2026")
        observe(1, 0.55, 0.18, "Opening balance")
        observe(1, 0.85, 0.18, "100.00 EUR")
        observe(1, 0.55, 0.42, "Closing balance")
        observe(1, 0.85, 0.42, "98.00 EUR")
        for y, label in enumerate(("Account holder", "Name:", "Example",
                                   "Address:", "First line", "Second line"), start=7):
            observe(1, 0.076, y / 50, label)
        for y, label in enumerate(("Account details", "Account number:", "1234", "Account name:",
                                   "Example Account", "Account currency:", "EUR", "IBAN:", "EX0000"),
                                  start=15):
            observe(1, 0.076, y / 50, label)

        transactions = [
            ("0012****0034, Example card shop, -1234.50 EUR", "1,234.50 EUR", "0.00 EUR"),
            ("Example refund", "0.00 EUR", "2.00 EUR"),
        ]
        columns = [0.076, 0.19, 0.30, 0.43, 0.64, 0.77, 0.88]
        for page, top in [(1, 0.59), (2, 0.14)]:
            for x, label in zip(columns, ["Date", "Ordered via", "Type", "Description",
                                          "Exch. rate", "Debit", "Credit"]):
                observe(page, x, top, label)
            description, debit, credit = transactions[page - 1]
            for x, label in zip(columns, [f"0{page}.10.2026 10:00", "Card", "POS",
                                          description, "1.0000", debit, credit]):
                observe(page, x, top + 0.05, label)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            uploader = root / "uploads.sqlite"
            budget = root / "budget.sqlite"
            deploy_resource(RESOURCES / "uploader", uploader)
            deploy_resource(RESOURCES / "personal_budget", budget, attachments={"uploader": uploader})
            pages = [{"number": number, "width": 594, "height": 846} for number in (1, 2)]
            with closing(sqlite3.connect(uploader)) as db, db:
                for key, tokens in [("a" * 64, observations), ("b" * 64, observations[1:])]:
                    file = {"meta": {"sha256": key, "fileName": "statement.pdf"},
                            "layout": {"version": 0, "source": {}, "pages": pages,
                                       "observations": tokens}}
                    db.execute("INSERT INTO uploaded_files VALUES (?, ?, ?)",
                               (key, "2026-10-25", json.dumps(file)))

            resources = {
                "uploader": {"database": str(uploader), "eventSource": "ready_events",
                             "triggers": [], "attachments": []},
                "personal_budget": {"database": str(budget), "eventSource": json.loads(
                    (RESOURCES / "personal_budget/index.json").read_text())["eventSource"],
                                    "triggers": [{"event": "file.ready",
                                                  "attributes": {"select": "tag:upload+"}}],
                                    "attachments": ["uploader"]},
            }
            queue = root / "queue.sqlite"
            for _ in range(2):
                poll(RESOURCES, queue, resources, [str(extractor)])
            with closing(sqlite3.connect(queue)) as db:
                self.assertEqual(db.execute(
                    "SELECT unique_key, completed FROM events WHERE event='pdf.extract'"
                ).fetchall(), [("a" * 64, 1)])
            with closing(sqlite3.connect(budget)) as db:
                self.assertEqual(db.execute(
                    "SELECT unique_key FROM icard_monthly_pdf_jobs"
                ).fetchall(), [("a" * 64,)])
                rows = db.execute("SELECT block, records FROM icard_monthly_pdf_blocks").fetchall()
                self.assertEqual(len(rows), 4)
                blocks = {name: json.loads(records) for name, records in rows}
                self.assertEqual([record["description"] for record in blocks["transactions"]],
                                 [row[0] for row in transactions])
                self.assertEqual(blocks["holder"][1]["lines"], ["First line", "Second line"])
                self.assertEqual(len(blocks["account"]), 4)
                self.assertEqual(len(blocks["summary"]), 3)

                fields = db.execute("""
                    SELECT source_row, field, value_json, uploaded_at
                    FROM icard_transactions
                    WHERE source = 'icard_transactions_pdf'
                    ORDER BY source_row, field
                """).fetchall()
                by_row = {}
                for source_row, field, value, uploaded_at in fields:
                    self.assertEqual(uploaded_at, "2026-10-25")
                    by_row.setdefault(source_row, {})[field] = json.loads(value)
                self.assertEqual(list(by_row), [1, 2])
                self.assertEqual(by_row[1]["unique_id"], "2026-10-01T10:00|-1234.5|EUR|1")
                self.assertEqual(by_row[1]["amount"], "-1234.5")
                self.assertEqual(by_row[1]["merchant"], "Example card shop")
                self.assertEqual(by_row[1]["card_reference"], "00120034")
                self.assertEqual(by_row[1]["ordered_via"], "Card")
                self.assertEqual(by_row[1]["exchange_rate"], "1.0000")
                self.assertEqual(by_row[2]["amount"], "2")
                self.assertEqual(by_row[2]["description"], "Example refund")
                self.assertNotIn("merchant", by_row[2])
                self.assertEqual(db.execute("""
                    SELECT event, unique_key FROM resource_events
                """).fetchall(), [("pdf.extract", "a" * 64)])
