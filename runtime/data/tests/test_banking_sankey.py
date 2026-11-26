import sqlite3
import unittest
from pathlib import Path

from scripts.sqlite_test_support import model_sql, model_views

RESOURCE = Path(__file__).resolve().parents[3] / "examples/ui-vega/.datapath/resources/banking"


class BankingSankeyTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("""
            CREATE TABLE transactions_analytics_context(
                occurred_at, analytics_day, provider_id, subject_id, unique_key,
                currency, value, transaction_type, description, source_unique_key,
                analytics_flow, analytics_categories)
        """)
        self.db.execute("CREATE TABLE transactions_stable(provider_id, subject_id, unique_key, details, account_hint, card_hint)")
        self.db.execute("CREATE VIEW sankey_evidence AS " +
                        model_sql(RESOURCE, "sankey_evidence"))

    def add(self, key, amount, kind, *, subject="roman", currency="EUR",
            day="2026-10-01", description="", details="", categories='["Food"]',
            reference="", provider="icard"):
        self.db.execute("INSERT INTO transactions_analytics_context VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (day + "T10:00:00", day, provider, subject, key, currency,
                         amount, kind, description, reference,
                         "Расходы" if amount < 0 else "Доходы", categories))
        self.db.execute("INSERT INTO transactions_stable VALUES (?,?,?,?,?,?)",
                        (provider, subject, key, details, None, None))

    def test_sankey_resolves_the_full_view_dependency_chain(self):
        with sqlite3.connect(":memory:") as connection:
            connection.executescript("""
                CREATE TABLE published_transactions(
                    provider_id, subject_id, unique_key, occurred_at, value, currency, merchant, payload_json);
                CREATE TABLE transaction_publication_sources(provider_id, subject_id, unique_key, sha256, format_id);
                CREATE TABLE transaction_import_files(provider_id, subject_id, sha256, filename);
            """)
            for name in ("tag_events", "tag_rule_events", "tag_link_events"):
                connection.execute(f"CREATE TABLE {name} ({model_sql(RESOURCE, name)})")
            for name in model_views(RESOURCE):
                connection.execute(f"CREATE VIEW {name} AS {model_sql(RESOURCE, name)}")
            self.assertEqual(connection.execute("SELECT * FROM sankey_evidence").fetchall(), [])

    def test_mirrored_balance_transfer_preserves_direction_once(self):
        details = "REF, EUR Salary, Savings, exchange info"
        self.add("out", -100, "Balance transfer", details=details)
        self.add("in", 100, "Balance transfer", details=details)
        self.add("same_amount_other_day", -100, "Balance transfer", day="2026-10-02", details=details)
        self.add("other_currency", 100, "Balance transfer", currency="USD", details=details)
        self.assertEqual(self.db.execute("""
            SELECT kind, source, target, currency, amount FROM sankey_evidence
            WHERE kind = 'account_transfer'
        """).fetchall(), [("account_transfer", "EUR Salary", "Savings", "EUR", 100)])
        self.assertEqual(self.db.execute("""
            SELECT count(*) FROM sankey_evidence WHERE kind = 'unresolved_transfer'
        """).fetchone(), (2,))

    def test_ambiguous_mirror_does_not_create_transfer(self):
        details = "REF, Savings, EUR Salary, exchange info"
        self.add("out", -100, "Balance transfer", details=details)
        self.add("out2", -100, "Balance transfer", details=details)
        self.add("in", 100, "Balance transfer", details=details)
        self.assertEqual(self.db.execute("SELECT DISTINCT kind FROM sankey_evidence").fetchall(),
                         [("unresolved_transfer",)])

    def test_card_categories_conserve_purchases_without_counting_other_debits(self):
        self.add("pos", -20, "POS Payment", description="*1234, Shop",
                 categories='["Food","Other","Food"]')
        self.add("online", -8, "Online payment", reference="CACNP00000000000")
        self.add("uncertain", -5, "Online payment")
        self.add("atm", -100, "Cash withdrawal", description="*1234, ATM")
        self.add("refund", 4, "POS Payment", description="*1234, Shop")
        self.add("test", -20, "POS Payment", provider="acceptance-bank-a")
        self.assertEqual(self.db.execute("""
            SELECT source, target, amount FROM sankey_evidence
            WHERE kind = 'card_spend' ORDER BY 1,2
        """).fetchall(), [("", "Food", 8), ("1234", "Food", 10), ("1234", "Other", 10)])

    def test_cross_profile_candidates_require_unique_reciprocal_entries(self):
        self.add("send", -30, "Internal Transfer", reference="MTIPS00000000000")
        self.add("receive", 30, "Internal Transfer", subject="bozhena", reference="MTIPR00000000000")
        self.add("unmatched", -40, "Internal Transfer", reference="MTIPS00000000000")
        self.add("wrong_currency", 40, "Internal Transfer", subject="bozhena", currency="USD",
                 reference="MTIPR00000000000")
        self.assertEqual(self.db.execute("""
            SELECT source, target, amount FROM sankey_evidence WHERE kind = 'profile_transfer_candidate'
        """).fetchall(), [("roman", "bozhena", 30)])
        self.add("ambiguous", 30, "Internal Transfer", subject="other", reference="MTIPR00000000000")
        self.assertEqual(self.db.execute("""
            SELECT count(*) FROM sankey_evidence WHERE kind = 'profile_transfer_candidate'
        """).fetchone(), (0,))

    def test_salary_is_shown_only_for_the_incoming_profile(self):
        self.add("salary", 2000, "Received bank transfer", reference="MTBTR00000000000",
                 details="REF, Employer, ZAPLATA October")
        self.add("other", 80, "Received bank transfer", reference="MTBTR00000000000",
                 details="REF, Gift")
        self.add("other_profile", 100, "Received bank transfer", subject="bozhena",
                 details="REF, ZAPLATA October")
        self.assertEqual(self.db.execute("""
            SELECT source, target, amount FROM sankey_evidence WHERE kind = 'salary'
        """).fetchall(), [("Зарплата", "EUR Salary", 2000)])
