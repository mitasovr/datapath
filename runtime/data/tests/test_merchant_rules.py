import sqlite3
import json
import unittest
from pathlib import Path

RESOURCE = Path(__file__).resolve().parents[3] / "examples/ui-vega/.datapath/resources/banking"


class MerchantRulesTest(unittest.TestCase):
    def test_editors_expose_only_pattern_and_replacement(self):
        for name in ("transactions", "merchant-rules"):
            elements = json.loads((RESOURCE / "ui" / f"{name}.json").read_text())["elements"]
            for element in elements.values():
                if element["type"] != "Form":
                    continue
                controls = [elements[key] for key in element["children"]]
                visible = [c["props"]["name"] for c in controls if c["type"] in ("TextInput", "SelectInput")]
                self.assertEqual(visible, ["pattern", "merchant"])
                hidden = {c["props"]["name"] for c in controls if c["type"] == "HiddenInput"}
                self.assertTrue({"provider_id", "rule_id"} <= hidden)
                initial = element["props"]["initialValues"]
                self.assertEqual(initial["match_type"], "like")
                self.assertEqual(initial["subject_id"], "")
                self.assertEqual(initial["priority"], "0")

    def test_preview_fixture_agrees_with_sqlite_like(self):
        cases = json.loads((Path(__file__).resolve().parents[2] / "contracts/fixtures/like-cases.json").read_text())
        for case in cases:
            with self.subTest(pattern=case["pattern"]):
                self.assertEqual(bool(self.db.execute("SELECT ? LIKE ? ESCAPE '\\'", (case["value"], case["pattern"])).fetchone()[0]), case["matches"])
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
          CREATE TABLE merchant_rule_events(uuid TEXT, created_at TEXT, rule_id TEXT,
            match_type TEXT, pattern TEXT, merchant TEXT, provider_id TEXT,
            subject_id TEXT, priority TEXT, enabled TEXT);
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
        self.db.execute("CREATE VIEW merchant_rules_current AS " + (RESOURCE / "storage/merchant-rules-current.sql").read_text())
        self.db.execute("CREATE TABLE transaction_file_labels (provider_id TEXT, subject_id TEXT, unique_key TEXT, source_files TEXT)")
        self.db.execute("CREATE VIEW transactions_current AS " + (RESOURCE / "storage/transactions-current.sql").read_text())

    def event(self, event, rule=None, pattern="%BILLA%", merchant="BILLA", provider="icard", priority="100", match_type="like"):
        self.db.execute("INSERT INTO merchant_rule_events VALUES (?,?,?,?,?,?,?,?,?,?)", (event, "2026-10-01", rule, match_type, pattern, merchant, provider, "ignored-owner", priority, "1"))

    def rows(self):
        return {r["unique_key"]: dict(r) for r in self.db.execute("SELECT * FROM transactions_current")}

    def test_like_rules_apply_to_all_owners_and_preserve_stable_rows(self):
        original = list(map(tuple, self.db.execute("SELECT * FROM transactions_stable")))
        self.event("rule-a")
        rows = self.rows()
        for key in ["a", "b", "c"]:
            self.assertEqual(rows[key]["merchant"], "BILLA")
        self.assertEqual(rows["e"]["merchant"], "BILLA 253 07 SOFIA BGR")
        self.event("version-2", "rule-a", merchant="BILLA updated")
        self.assertEqual(self.rows()["a"]["merchant"], "BILLA updated")
        self.assertEqual(self.rows()["a"]["merchant_rule_id"], "rule-a")
        self.assertEqual(self.db.execute("SELECT count(*) FROM merchant_rules_current").fetchone()[0], 1)
        self.event("literal", pattern=r"%SHOP\_\%%", merchant="Literal")
        self.assertEqual(self.rows()["d"]["merchant"], "Literal")
        self.assertEqual(list(map(tuple, self.db.execute("SELECT * FROM transactions_stable"))), original)

    def test_latest_matching_rule_wins_without_priorities_or_conflicts(self):
        self.event("first", priority="999999")
        self.event("second", merchant="Newest", priority="-999999")
        self.assertEqual(self.rows()["a"]["merchant"], "Newest")
        self.assertEqual(self.rows()["a"]["merchant_rule_id"], "second")
        self.assertEqual(self.rows()["a"]["merchant_rule_status"], "matched")
        self.event("edit-first", "first", merchant="Edited first")
        self.assertEqual(self.rows()["a"]["merchant"], "Edited first")
        self.assertEqual(self.rows()["a"]["merchant_rule_id"], "first")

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

    def test_legacy_exact_rules_keep_literal_patterns_in_history(self):
        self.event("legacy", pattern="SHOP_% literal", merchant="Legacy", match_type="exact")
        self.assertEqual(self.rows()["d"]["merchant"], "Legacy")
