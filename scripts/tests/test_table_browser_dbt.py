"""Build the shared physical-browser model with the SQLite dbt worker."""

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
class TableBrowserDbtTest(unittest.TestCase):
    def test_build_discovers_physical_columns_and_preserves_sqlite_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            resource = root / "resource"
            models = resource / "dbt/models"
            models.mkdir(parents=True)
            (resource / "dbt/dbt_project.yml").write_text(json.dumps({
                "name": "fixture", "version": "1.0", "config-version": 2, "profile": "pipeline",
                "models": {"fixture": {"+tags": ["normalize"]}},
            }))
            (resource / "dbt/packages.yml").write_text(
                "packages:\n  - local: \"{{ env_var('DATAPATH_DBT_PACKAGES_ROOT') }}/datapath_browse\"\n"
            )
            (models / "sources.yml").write_text(json.dumps({
                "version": 2,
                "sources": [{"name": "physical", "schema": "main", "tables": [
                    {"name": "mixed_rows", "identifier": 'MiXed " Rows'},
                ]}],
            }))
            (models / "empty_view.sql").write_text(
                "{{ config(materialized='view', alias='Empty View') }} "
                "select cast(1 as integer) as id, 'unused' as label where 0"
            )
            (models / "browse_table.sql").write_text(
                "{{ datapath_browse.browse(source('physical', 'mixed_rows'), ['first key', 'last key']) }}\n"
                "union all\n{{ datapath_browse.browse('empty_view', 'id', parent='MiXed \" Rows') }}"
            )
            database = root / "data.sqlite"
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute(
                    'CREATE TABLE "MiXed "" Rows"("first key", "last key", "MiXed "" Payload", amount REAL, '
                    'extra TEXT GENERATED ALWAYS AS (typeof("first key")) VIRTUAL)'
                )
                connection.executemany('INSERT INTO "MiXed "" Rows" VALUES (?, ?, ?, ?)', [
                    (10, "a,b", 9007199254740993, 1.2345678901234567),
                    (2, "a,b", None, float("inf")),
                    ("2", "a,b", b"\x00\xff", float("-inf")),
                    (b"2", "a,b", 'quoted" and nul\0', -0.00000000000000012345678901234567),
                ])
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
                    cwd=resource / "dbt", env=env, capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            macros = json.loads((models.parent / "target/manifest.json").read_text())["macros"]
            self.assertNotIn("macro.datapath_browse.physical_table", set(macros))
            with closing(sqlite3.connect(database)) as connection:
                relation = 'MiXed " Rows'
                tables = connection.execute(
                    "SELECT table_name, relation_type, row_count, parent_table FROM browse_table "
                    "WHERE kind='table' ORDER BY table_name"
                ).fetchall()
                self.assertEqual(tables, [("Empty View", "view", 0, relation), (relation, "table", 4, "")])
                self.assertEqual(connection.execute(
                    "SELECT column_name, column_ordinal, declared_type FROM browse_table "
                    "WHERE kind='column' AND table_name=? ORDER BY column_ordinal", (relation,)
                ).fetchall(), [
                    ("first key", 0, ""), ("last key", 1, ""), ('MiXed " Payload', 2, ""),
                    ("amount", 3, "REAL"), ("extra", 4, "TEXT"),
                ])
                self.assertEqual(connection.execute(
                    "SELECT column_name FROM browse_table WHERE kind='column' AND table_name='Empty View' "
                    "ORDER BY column_ordinal"
                ).fetchall(), [("id",), ("label",)])
                cells = connection.execute(
                    "SELECT row_key, row_ordinal, cell_type, cell_value FROM browse_table "
                    "WHERE kind='cell' AND table_name=? AND column_name=? ORDER BY row_ordinal",
                    (relation, 'MiXed " Payload'),
                ).fetchall()
                self.assertEqual(len({row[0] for row in cells}), 4)
                self.assertEqual([row[1:] for row in cells], [
                    (1, "null", None), (2, "integer", "9007199254740993"),
                    (3, "blob", "00FF"), (4, "text", 'quoted" and nul\0'),
                ])
                numbers = connection.execute(
                    "SELECT cell_value FROM browse_table WHERE kind='cell' AND table_name=? "
                    "AND column_name='amount' ORDER BY row_ordinal", (relation,)
                ).fetchall()
                self.assertEqual([float(value) for value, in numbers], [
                    float("inf"), 1.2345678901234567, float("-inf"), -0.00000000000000012345678901234567,
                ])
                self.assertEqual(connection.execute(
                    "SELECT relation_sql FROM browse_table WHERE kind='table' AND table_name=?", (relation,)
                ).fetchone()[0], connection.execute(
                    "SELECT sql FROM sqlite_schema WHERE name=?", (relation,)
                ).fetchone()[0])
