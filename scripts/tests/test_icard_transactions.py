import json
from pathlib import Path
import unittest

from runtime.data.scripts.dbt_storage import deploy_resource
from scripts.sqlite_test_support import build_resource
from scripts.tests.test_personal_budget_browser import RESOURCE


class ICardTransactionsTest(unittest.TestCase):
    def test_bank_journal_preserves_versions_and_identical_operations(self):
        db = build_resource(self, RESOURCE)
        payment = ["20.10.2026 14:35", "Payment", "*0034, Store, Sofia, -5.25 USD\n", "", 4.5, "EUR", None, None]
        credit = ["20.10.2026 14:35", "Credit", "Unstructured", "Reference", None, None, 4.5, "EUR"]
        statement = {"tables": [{"rows": [None] * 10 + [payment, credit, payment]}]}
        for upload in ("first", "second"):
            db.execute("INSERT INTO icard_uploaded_statements VALUES (?, ?, ?)",
                       (upload, "2026-10-25T00:00:00Z", json.dumps(statement)))
        db.commit()
        database = Path(db.execute("PRAGMA database_list").fetchone()[2])
        deploy_resource(RESOURCE, database, selector="icard_xls_transactions")
        rows = db.execute(
            "SELECT row_id, field_unique_key, event_id, upload_id, uploaded_at, source_row, "
            "field, value_json FROM icard_transactions"
        ).fetchall()
        self.assertEqual(len(rows), len({row[2] for row in rows}))
        self.assertEqual(len(rows), db.execute(
            "SELECT count(*) FROM icard_xls_transactions").fetchone()[0])
        by_operation = {}
        for row_id, field_key, event, upload, uploaded_at, line, field, value in rows:
            self.assertEqual(json.loads(field_key), [row_id, field])
            self.assertEqual(json.loads(event), [upload, line, field])
            if field == "unique_id":
                self.assertEqual(json.loads(value), row_id)
            self.assertEqual(uploaded_at, "2026-10-25T00:00:00Z")
            by_operation.setdefault((upload, line), {})[field] = json.loads(value)
        self.assertEqual(len(by_operation), 6)
        for line in (11, 12, 13):
            self.assertEqual(by_operation["first", line], by_operation["second", line])
        first, incoming, repeat = (by_operation["first", line] for line in (11, 12, 13))
        self.assertEqual(first["unique_id"], "2026-10-20T14:35|-4.5|EUR|1")
        self.assertEqual(repeat["unique_id"], "2026-10-20T14:35|-4.5|EUR|2")
        self.assertEqual(incoming["unique_id"], "2026-10-20T14:35|4.5|EUR|1")
        self.assertEqual(first["merchant"], "Store, Sofia")
        self.assertEqual(first["card_reference"], "0034")
        self.assertEqual(first["description"], payment[2])
        self.assertEqual(first["description_amount"], "-5.25")
        self.assertEqual(first["description_currency"], "USD")
        self.assertEqual(incoming["description"], "Unstructured")
        self.assertNotIn("merchant", incoming)
