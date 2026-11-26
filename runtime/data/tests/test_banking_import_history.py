import sqlite3
import unittest
from pathlib import Path

from scripts.sqlite_test_support import model_sql


class BankingImportHistoryTest(unittest.TestCase):
    def test_projects_safe_filenames_and_publication_status(self):
        resource = Path(__file__).resolve().parents[3] / "examples/ui-vega/.datapath/resources/banking"
        with sqlite3.connect(":memory:") as db:
            db.executescript("""
                CREATE TABLE bank_statement_imports(uuid, source_instance_id, created_at, provider_id, subject_id, tables);
                CREATE TABLE transaction_publication_inputs(import_id, rows_json);
                CREATE TABLE transaction_import_files(provider_id, subject_id, sha256, filename);
                INSERT INTO transaction_import_files VALUES
                  ('bank','owner','abc','statement.xls'), ('bank','other','abc','private.xls');
                INSERT INTO transaction_publication_inputs VALUES ('published','[]'), ('legacy','[]');
                INSERT INTO bank_statement_imports VALUES
                  ('published','source','date','bank','owner','[{"_datapath":{"sourceFileSha256":"abc"}},{"_datapath":{"sourceFileSha256":"abc"}}]'),
                  ('legacy','source','date','bank','owner','[]'),
                  ('retained','source','date','bank','owner','[]'),
                  ('unbound',NULL,'date','bank','owner','[]');
            """)
            db.execute("CREATE VIEW source_import_history AS " + model_sql(resource, "source_import_history"))
            rows = db.execute("SELECT uuid, source_files, publication_status FROM source_import_history ORDER BY uuid").fetchall()
            self.assertEqual(rows, [
                ('legacy', None, 'Published'),
                ('published', 'statement.xls', 'Published'),
                ('retained', None, 'Unpublished'),
            ])

    def test_graphql_exposes_history_columns(self):
        import json

        resource = Path(__file__).resolve().parents[3] / "examples/ui-vega/.datapath/resources/banking"
        objects = json.loads((resource / "hasura/subgraph.json").read_text())["objects"]
        definitions = {item["kind"]: item["definition"] for item in objects
                       if item["definition"].get("name") == "source_import_history"
                       or item["definition"].get("typeName") == "source_import_history"}
        connector = next(item["definition"] for item in objects if item["kind"] == "DataConnectorLink")
        fields = connector["schema"]["schema"]["object_types"]["source_import_history"]["fields"]
        for name in ("source_files", "publication_status"):
            self.assertIn(name, fields)
            self.assertIn(name, {field["name"] for field in definitions["ObjectType"]["fields"]})
            self.assertIn(name, definitions["ObjectType"]["dataConnectorTypeMapping"][0]["fieldMapping"])
            self.assertIn(name, definitions["TypePermissions"]["permissions"][0]["output"]["allowedFields"])
