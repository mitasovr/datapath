import json
import pathlib
import sqlite3
import unittest


REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[2]
PROJECT_ROOT = REPOSITORY_ROOT / ".datapath"
RESOURCE_ROOT = PROJECT_ROOT / "resources" / "incoming_files"


class ExtractedFieldResourceContractTests(unittest.TestCase):
    def read_json(self, relative_path: str):
        return json.loads((RESOURCE_ROOT / relative_path).read_text())

    def test_project_registers_the_incoming_files_resource(self):
        project = json.loads((PROJECT_ROOT / "project.json").read_text())
        self.assertIn({"path": "resources/incoming_files"}, project["resources"])

    def test_resource_indexes_the_field_event_contract_and_read_models(self):
        index = self.read_json("index.json")
        self.assertEqual(index["id"], "incoming_files")
        self.assertEqual(index["dataTypes"], ["data-types/extracted_field_event.json"])
        self.assertEqual(index["storage"]["path"], "incoming-files.sqlite")
        self.assertEqual(
            {view["id"] for view in index["storage"]["views"]},
            {"extracted_field_history", "extracted_fields_current"},
        )
        self.assertEqual(
            {query["id"] for query in index["queries"]},
            {"extracted_field_history", "extracted_fields_current"},
        )

    def test_schema_requires_complete_addressable_field_events(self):
        declaration = self.read_json("data-types/extracted_field_event.json")
        self.assertEqual(declaration["type"], "extracted_field_event")
        self.assertEqual(declaration["table"], "extracted_field_events")
        schema = self.read_json("schemas/extracted-field-event.schema.json")
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(
            set(schema["required"]),
            {"type", "container_uuid", "record_uuid", "field", "value"},
        )
        self.assertEqual(schema["properties"]["container_uuid"]["format"], "uuid")
        self.assertEqual(schema["properties"]["record_uuid"]["format"], "uuid")
        uuid_pattern = schema["properties"]["container_uuid"]["pattern"]
        self.assertEqual(schema["properties"]["record_uuid"]["pattern"], uuid_pattern)
        self.assertIn("[0-9a-fA-F]{8}", uuid_pattern)
        self.assertEqual(schema["properties"]["value"]["type"], ["string", "null"])
        self.assertNotIn("maxLength", schema["properties"]["value"])

    def test_sql_preserves_history_order_and_hides_deleted_records(self):
        history = (RESOURCE_ROOT / "storage/extracted-field-history.sql").read_text()
        current = (RESOURCE_ROOT / "storage/extracted-fields-current.sql").read_text()
        self.assertIn("FROM extracted_field_events", history)
        self.assertIn("row_order", history)
        self.assertIn("field_order", history)
        self.assertIn("row_number() OVER", current)
        self.assertIn("field = 'deleted'", current)
        self.assertIn("coalesce(deleted.value, '0') <> '1'", current)
        self.assertIn("ranked.field <> 'deleted'", current)

    def test_graphql_exposes_history_and_current_cells_with_stable_order(self):
        history = (RESOURCE_ROOT / "graphql/extracted-field-history.graphql").read_text()
        current = (RESOURCE_ROOT / "graphql/extracted-fields-current.graphql").read_text()
        self.assertIn("incoming_files__data__extracted_field_history", history)
        self.assertIn("container_uuid", history)
        self.assertIn("record_uuid", history)
        self.assertIn("incoming_files__data__extracted_fields_current", current)
        self.assertIn("container_order: desc", current)
        self.assertIn("row_order: asc", current)
        self.assertIn("field_order: asc", current)

    def test_sql_views_preserve_order_latest_values_and_tombstones(self):
        connection = sqlite3.connect(":memory:")
        connection.execute(
            """CREATE TABLE extracted_field_events (
                uuid TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                container_uuid TEXT NOT NULL, record_uuid TEXT NOT NULL,
                field TEXT NOT NULL, value TEXT
            )"""
        )
        events = [
            ("e1", "2026-01-01T00:00:00Z", "table-a", "row-a", "product", "Tea"),
            ("e2", "2026-01-01T00:00:01Z", "table-a", "row-a", "price", "3"),
            ("e3", "2026-01-01T00:00:02Z", "table-a", "row-b", "product", "Coffee"),
            ("e4", "2026-01-01T00:00:03Z", "table-a", "row-a", "price", "4"),
            ("e5", "2026-01-01T00:00:04Z", "table-a", "row-b", "deleted", "1"),
        ]
        connection.executemany(
            "INSERT INTO extracted_field_events VALUES (?, ?, ?, ?, ?, ?)", events
        )
        history_sql = (RESOURCE_ROOT / "storage/extracted-field-history.sql").read_text()
        current_sql = (RESOURCE_ROOT / "storage/extracted-fields-current.sql").read_text()
        connection.execute(f"CREATE VIEW extracted_field_history AS {history_sql}")
        connection.execute(f"CREATE VIEW extracted_fields_current AS {current_sql}")
        history = connection.execute(
            "SELECT record_uuid, field, value FROM extracted_field_history "
            "ORDER BY row_order, field_order, created_at"
        ).fetchall()
        self.assertEqual(len(history), 5)
        current = connection.execute(
            "SELECT record_uuid, field, value FROM extracted_fields_current "
            "ORDER BY row_order, field_order"
        ).fetchall()
        self.assertEqual(current, [("row-a", "product", "Tea"), ("row-a", "price", "4")])


if __name__ == "__main__":
    unittest.main()
