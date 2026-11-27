"""Build the priority macro through dbt against a SQLite field journal."""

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
class JournalPriorityTest(unittest.TestCase):
    def test_priority_preserves_history_and_resolves_current_values(self):
        # The final two columns are the expected effective version and current flag.
        events = [
            ("a", "label", 1, None, "invoice", "import", None, 0),
            ("a", "label", 2, "set", "manual", "user", None, 0),
            ("a", "label", 3, "", "later import", "import", None, 0),
            ("a", "label", 4, "release", None, "user", None, 0),
            ("a", "label", 5, "set", None, "user", 5, 1),
            ("a", "label", 6, None, "latest import", "import", None, 0),
            ("a", "amount", 1, "set", 250, "user", None, 0),
            ("a", "amount", 2, None, 200, "import", 2, 0),
            ("a", "amount", 3, "release", None, "user", None, 0),
            ("a", "amount", 4, "", "", "import", 4, 1),
            ("b", "label", 1, "set", "manual", "user", None, 0),
            ("b", "label", 2, "release", None, "user", None, 0),
            ("b", "label", 3, "release", None, "user", None, 0),
            ("b", "amount", 1, "", None, "user", 1, 0),
            ("b", "amount", 2, None, b"\x00\xff", "import", 2, 1),
            ("c", "label", -2, "set", "manual", "user", None, 0),
            ("c", "label", -1, "set", "", "user", -1, 1),
            ("d", "label", 0, None, "older baseline", "import", 0, 0),
            ("d", "label", 1, "set", "manual", "user", None, 0),
            ("d", "label", 2, "", "newer baseline", "import", 2, 1),
            ("d", "label", 3, "release", None, "user", None, 0),
            (None, "label", 1, None, "null row key", "import", 1, 1),
            ("d", None, 1, None, "null field key", "import", 1, 1),
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            models = root / "models"
            models.mkdir()
            (root / "dbt_project.yml").write_text(json.dumps({
                "name": "fixture", "version": "1.0", "config-version": 2, "profile": "pipeline",
            }))
            (root / "packages.yml").write_text(
                "packages:\n  - local: \"{{ env_var('DATAPATH_DBT_PACKAGES_ROOT') }}/datapath_browse\"\n"
            )
            (models / "sources.yml").write_text(json.dumps({
                "version": 2,
                "sources": [{"name": "physical", "schema": "main", "tables": [{"name": "events", "identifier": 'Events "source"'}]}],
            }))
            (models / "normalized.sql").write_text("select * from {{ datapath_browse.sqlite_identifier(source('physical', 'events').identifier) }}")
            for name, argument in (
                ("from_model", "'normalized'"),
                ("from_relation", "source('physical', 'events')"),
            ):
                (models / f"{name}.sql").write_text(
                    "{{ datapath_browse.with_priority("
                    + argument + ", 'row key', 'field', 'version', 'override') }}"
                )
            database = root / "data.sqlite"
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute(
                    'CREATE TABLE "Events ""source"""("row key", field, version, override, value, "extra payload")'
                )
                connection.executemany(
                    'INSERT INTO "Events ""source""" VALUES (?, ?, ?, ?, ?, ?)',
                    [event[:-2] for event in reversed(events)],
                )
            (root / "profiles.yml").write_text(json.dumps({
                "pipeline": {"target": "local", "outputs": {"local": {
                    "type": "sqlite", "threads": 1, "database": "fixture", "schema": "main",
                    "schemas_and_paths": {"main": str(database)}, "schema_directory": str(root),
                }}},
            }))
            env = {**os.environ, "DATAPATH_DBT_PACKAGES_ROOT": str(ROOT / "runtime/data/dbt_packages"),
                   "DBT_SEND_ANONYMOUS_USAGE_STATS": "false"}
            for command in ("deps", "build"):
                result = subprocess.run(
                    [os.environ["DATAPATH_DBT"], command, "--profiles-dir", str(root)],
                    cwd=root, env=env, capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with closing(sqlite3.connect(database)) as connection:
                for name in ("from_model", "from_relation"):
                    with self.subTest(model=name):
                        cursor = connection.execute(f"SELECT * FROM {name}")
                        self.assertEqual([column[0] for column in cursor.description], [
                            "row key", "field", "version", "override", "value", "extra payload",
                            "effective_version", "is_current",
                        ])
                        self.assertCountEqual(cursor.fetchall(), events)
                        self.assertEqual(connection.execute(
                            f"SELECT DISTINCT typeof(is_current) FROM {name}"
                        ).fetchall(), [("integer",)])
