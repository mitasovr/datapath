import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from runtime.data.scripts.dbt_storage import dbt_executable, deploy_resource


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
                ["20.10.2026 14:35", "Payment", "Example", "", 4.5, "EUR", None, None],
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
