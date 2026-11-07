import json
import sqlite3
import unittest
from pathlib import Path

BANKING = Path(__file__).resolve().parents[3] / "examples/ui-vega/.datapath/resources/banking"


class BankingTimeTest(unittest.TestCase):
    def test_all_statement_mappings_use_sofia_time(self):
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE bank_statement_imports(uuid, subject_id, provider_id, source_instance_id, tables, statement_times)")
            manifest = json.loads((BANKING / "index.json").read_text())
            for view in manifest["storage"]["views"]:
                db.execute(f'CREATE VIEW "{view["id"]}" AS ' + (BANKING / view["file"]).read_text())
            for view, source in [
                ("bulgarian_statement_transactions_v1", "Transactions"),
                ("icard_web_history_pdf_transactions_v1", "icard-web-history-pdf"),
                ("icard_mobile_monthly_pdf_transactions_v1", "icard-mobile-monthly-pdf"),
            ]:
                for local_time, expected in [
                    ("15.01.2026 12:34", "2026-01-15T12:34:00+02:00"),
                    ("15.07.2026 12:34", "2026-07-15T12:34:00+03:00"),
                    ("29.03.2026 02:59", "2026-03-29T02:59:00+02:00"),
                    ("29.03.2026 03:30", None),
                    ("29.03.2026 04:00", "2026-03-29T04:00:00+03:00"),
                    ("25.10.2026 02:59", "2026-10-25T02:59:00+03:00"),
                    ("25.10.2026 03:30", None),
                    ("25.10.2026 04:00", "2026-10-25T04:00:00+02:00"),
                    ("31.02.2026 12:34", None),
                ]:
                    with self.subTest(view=view, local_time=local_time):
                        db.execute("DELETE FROM bank_statement_imports")
                        row = dict(occurredAt=local_time, debit=1, debitCurrency="EUR",
                                   signedAmount=-1, currency="EUR",
                                   _datapath=dict(sourceTableId=source, physicalRowIndex=0))
                        if source == "icard-mobile-monthly-pdf":
                            row["date"], row["time"] = row.pop("occurredAt").split()
                        db.execute("INSERT INTO bank_statement_imports VALUES ('id','owner','bank','source',?,NULL)",
                                   (json.dumps([row]),))
                        self.assertEqual(db.execute(f'SELECT occurred_at FROM "{view}"').fetchall(), [(expected,)])
