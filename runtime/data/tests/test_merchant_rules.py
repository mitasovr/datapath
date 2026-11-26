import sqlite3
import json
import unittest
from pathlib import Path

from scripts.sqlite_test_support import model_sql

RESOURCE = Path(__file__).resolve().parents[3] / "examples/ui-vega/.datapath/resources/banking"


class MerchantRulesTest(unittest.TestCase):
    def test_preview_fixture_agrees_with_sqlite_like(self):
        cases = json.loads((Path(__file__).resolve().parents[2] / "contracts/fixtures/like-cases.json").read_text())
        for case in cases:
            with self.subTest(pattern=case["pattern"]):
                self.assertEqual(bool(self.db.execute("SELECT ? LIKE ? ESCAPE '\\'", (case["value"], case["pattern"])).fetchone()[0]), case["matches"])
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
          CREATE TABLE tag_events(uuid, created_at, tag_id, field, value);
          CREATE TABLE tag_rule_events(uuid, created_at, rule_id, pattern, tag_id, provider_id, deleted, match_field);
          CREATE TABLE tag_link_events(uuid, created_at, link_id, child_tag_id, parent_tag_id, deleted);
          CREATE TABLE transactions_stable(occurred_at TEXT, value REAL, currency TEXT,
            description TEXT, merchant TEXT, provider_id TEXT, subject_id TEXT,
            unique_key TEXT, source_unique_key TEXT, transaction_type TEXT);
        """)
        for key, merchant, person in [("a", "BILLA 253 07 SOFIA BGR", "one"),
                                      ("b", "BILLA 199 03 SOFIA BGR", "one"),
                                      ("c", "BILLA 253 07 SOFIA BGR", "two"),
                                      ("d", "SHOP_% literal", "one")]:
            self.db.execute("INSERT INTO transactions_stable VALUES ('2026-10-01',-2,'EUR',?,?, 'icard',?,?,NULL,'POS Payment')", (merchant, merchant, person, key))
        self.db.execute("INSERT INTO transactions_stable SELECT occurred_at,value,currency,description,merchant,'another-bank',subject_id,'e',source_unique_key,transaction_type FROM transactions_stable WHERE unique_key='a'")
        self.db.execute("CREATE TABLE transaction_file_labels (provider_id TEXT, subject_id TEXT, unique_key TEXT, source_files TEXT)")
        for name in ("tags_current", "tag_rules_current", "tag_links_current",
                     "transaction_tag_assignments", "transactions_tagged"):
            self.db.execute(f"CREATE VIEW {name} AS " + model_sql(RESOURCE, name))

    def rows(self):
        return {r["unique_key"]: dict(r) for r in self.db.execute("SELECT * FROM transactions_tagged")}

    def test_new_rule_suggestions_cover_requested_examples(self):
        for original, pattern, replacement in [
            ("Revolut**4516* Dublin IRL", "%Revolut%", "Revolut"),
            ("SumUp *EBAG.BG Sofiia BGR", "%EBAG.BG%", "EBAG.BG"),
            ("Spotify P47B68FFB2 Stockholm SWE", "%Spotify%", "Spotify"),
            ("BILLA 253 07 SOFIA BGR", "%BILLA%", "BILLA"),
            ("BAUHAUS-440 SOFIA BGR", "%BAUHAUS%", "BAUHAUS"),
        ]:
            with self.subTest(original=original):
                self.db.execute("UPDATE transactions_stable SET merchant=? WHERE unique_key='a'", (original,))
                row = self.rows()["a"]
                self.assertEqual(row["merchant_rule_pattern"], pattern)
                self.assertEqual(row["merchant_rule_replacement"], replacement)
                self.assertIsNone(row["merchant_rule_id"])
