"""Verify wide-to-journal conversion through the SQLite dbt adapter."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.environ.get("DATAPATH_DBT"), "requires SQLite dbt")
class ToJournalDbtTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.models = self.root / "models"
        self.models.mkdir()
        (self.root / "dbt_project.yml").write_text(json.dumps({
            "name": "fixture", "version": "1.0", "config-version": 2, "profile": "fixture",
            "models": {"fixture": {"+materialized": "table"}},
        }))
        (self.root / "packages.yml").write_text(
            "packages:\n  - local: \"{{ env_var('DATAPATH_DBT_PACKAGES_ROOT') }}/datapath_browse\"\n"
        )
        self.database = self.root / "data.sqlite"
        (self.root / "profiles.yml").write_text(json.dumps({
            "fixture": {"target": "local", "outputs": {"local": {
                "type": "sqlite", "threads": 1, "database": "fixture", "schema": "main",
                "schemas_and_paths": {"main": str(self.database)}, "schema_directory": str(self.root),
            }}},
        }))
        (self.models / "sources.yml").write_text(json.dumps({
            "version": 2, "sources": [{"name": "physical", "schema": "main", "tables": [
                {"name": "rows", "identifier": 'Wide " Rows'},
            ]}],
        }))
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute('CREATE TABLE "Wide "" Rows"("Row Key", "Change Version", "note \'""", amount)')
        self.assert_dbt_success("deps")

    def dbt(self, *args):
        env = {
            **os.environ,
            "DATAPATH_DBT_PACKAGES_ROOT": str(ROOT / "runtime/data/dbt_packages"),
            "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
        }
        return subprocess.run(
            [os.environ["DATAPATH_DBT"], *args, "--profiles-dir", str(self.root)],
            cwd=self.root, env=env, capture_output=True, text=True,
        )

    def assert_dbt_success(self, *args):
        result = self.dbt(*args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_discovers_fields_and_preserves_history_and_json_scalars(self):
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.executemany('INSERT INTO "Wide "" Rows" VALUES (?, ?, ?, ?)', [
                ("a", 1, 'null', 2**63 - 1),
                ("a", 2, None, 1.2345678901234567),
                ("a", 2, '42', -1.2345678901234567e-120),
                ("b", 1, 'quote" and nul\0', "false"),
                ("b", 2, "", 1.0),
            ])
        (self.models / "wide_rows.sql").write_text(
            """select * from main.{{ datapath_browse.sqlite_identifier(source('physical', 'rows').identifier) }}"""
        )
        (self.models / "discovered.sql").write_text(
            """{{ datapath_browse.to_journal('wide_rows', 'Row Key', 'Change Version') }}"""
        )
        (self.models / "selected.sql").write_text(
            """{{ datapath_browse.to_journal(ref('wide_rows'), 'Row Key', 'Change Version', ['AMOUNT']) }}"""
        )
        (self.models / "empty.sql").write_text(
            """{{ datapath_browse.to_journal(source('physical', 'rows'), 'Row Key', 'Change Version', []) }}"""
        )
        self.assert_dbt_success("build")
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(
                [row[1] for row in connection.execute("PRAGMA table_info(discovered)")],
                ["row_id", "field", "version", "value_json", "override"],
            )
            rows = connection.execute(
                "SELECT row_id, field, version, value_json, override FROM discovered"
            ).fetchall()
            self.assertTrue(all(type(value_json) is str for _, _, _, value_json, _ in rows))
            self.assertCountEqual(
                [(key, field, version, json.loads(value_json), override)
                 for key, field, version, value_json, override in rows],
                [
                    ("a", "note '\"", 1, "null", None),
                    ("a", "note '\"", 2, None, None),
                    ("a", "note '\"", 2, "42", None),
                    ("b", "note '\"", 1, 'quote" and nul\0', None),
                    ("b", "note '\"", 2, "", None),
                    ("a", "amount", 1, 2**63 - 1, None),
                    ("a", "amount", 2, 1.2345678901234567, None),
                    ("a", "amount", 2, -1.2345678901234567e-120, None),
                    ("b", "amount", 1, "false", None),
                    ("b", "amount", 2, 1.0, None),
                ],
            )
            self.assertCountEqual(
                connection.execute("SELECT * FROM selected").fetchall(),
                [row for row in rows if row[1] == "amount"],
            )
            integral_real = connection.execute(
                "SELECT value_json FROM selected WHERE row_id = 'b' AND version = 2"
            ).fetchone()[0]
            self.assertIs(type(json.loads(integral_real)), float)
            self.assertEqual(connection.execute("SELECT * FROM empty").fetchall(), [])

    def test_rejects_blobs_and_infinities(self):
        (self.models / "journal.sql").write_text(
            """{{ datapath_browse.to_journal(source('physical', 'rows'), 'Row Key', 'Change Version') }}"""
        )
        for value in (b"\x00\xff", float("inf"), float("-inf")):
            with self.subTest(value=value):
                with closing(sqlite3.connect(self.database)) as connection, connection:
                    connection.execute('DELETE FROM "Wide "" Rows"')
                    connection.execute('INSERT INTO "Wide "" Rows" VALUES (?, ?, ?, ?)', ("a", 1, None, value))
                result = self.dbt("build")
                output = result.stdout + result.stderr
                self.assertNotEqual(result.returncode, 0, output)
                self.assertRegex(output, r"JSON cannot hold BLOB values|malformed JSON")
