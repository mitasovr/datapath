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
        self.assertIn(
            {"path": "resources/incoming_files", "prefix": "incoming-files"},
            project["resources"],
        )

    def test_resource_indexes_the_field_event_contract_and_read_models(self):
        index = self.read_json("index.json")
        self.assertEqual(index["id"], "incoming_files")
        self.assertEqual(
            index["dataTypes"],
            ["data-types/extracted_field_event.json", "data-types/file_event.json"],
        )
        self.assertEqual(index["storage"]["path"], "incoming-files.sqlite")
        self.assertTrue(
            {"extracted_field_history", "extracted_fields_current"}.issubset(
                {view["id"] for view in index["storage"]["views"]}
            )
        )
        self.assertTrue(
            {"extracted_field_history", "extracted_fields_current"}.issubset(
                {query["id"] for query in index["queries"]}
            )
        )

    def test_resource_indexes_file_lifecycle_history_and_current_state(self):
        index = self.read_json("index.json")
        view_ids = {view["id"] for view in index["storage"]["views"]}
        query_ids = {query["id"] for query in index["queries"]}
        self.assertTrue({"file_event_history", "file_state"}.issubset(view_ids))
        self.assertTrue({"file_event_history", "file_state"}.issubset(query_ids))
        declaration = self.read_json("data-types/file_event.json")
        self.assertEqual(declaration, {
            "type": "file_event",
            "schema": "schemas/file-event.schema.json",
            "table": "file_events",
        })

    def test_file_event_schema_constrains_lifecycle_fields_and_statuses(self):
        schema = self.read_json("schemas/file-event.schema.json")
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(
            set(schema["required"]), {"type", "file_uuid", "field", "value"}
        )
        self.assertIn("pattern", schema["properties"]["file_uuid"])
        self.assertEqual(
            schema["properties"]["field"]["enum"],
            [
                "original_name",
                "media_type",
                "stored_path",
                "byte_size",
                "content_sha256",
                "adoption_key",
                "source_kind",
                "status",
                "error_code",
                "error_message",
                "retry_count",
            ],
        )
        variants = {
            variant["properties"]["field"]["const"]: variant["properties"]["value"]
            for variant in schema["oneOf"]
        }
        self.assertEqual(set(variants), set(schema["properties"]["field"]["enum"]))
        self.assertEqual(
            variants["stored_path"]["pattern"],
            "^(?!/)(?!.*(?:^|/)\\.\\.(?:/|$)).+$",
        )
        self.assertEqual(variants["byte_size"]["pattern"], "^(0|[1-9][0-9]*)$")
        self.assertEqual(variants["retry_count"]["pattern"], "^(0|[1-9][0-9]*)$")
        self.assertEqual(variants["content_sha256"]["pattern"], "^[0-9a-f]{64}$")
        self.assertEqual(variants["adoption_key"]["minLength"], 1)
        self.assertEqual(
            variants["source_kind"]["enum"],
            [
                "share_extension",
                "document_picker",
                "photo_library",
                "camera",
                "app_inbox",
            ],
        )
        self.assertEqual(variants["error_code"]["type"], ["string", "null"])
        self.assertEqual(variants["error_message"]["type"], ["string", "null"])
        status_variants = [
            variant for variant in schema["oneOf"]
            if variant["properties"]["field"].get("const") == "status"
        ]
        self.assertEqual(
            status_variants[0]["properties"]["value"]["enum"],
            ["received", "queued", "processing", "completed", "failed"],
        )

    def test_file_lifecycle_graphql_and_hasura_expose_typed_current_state(self):
        query = (RESOURCE_ROOT / "graphql/file-state.graphql").read_text()
        self.assertIn("created_at: desc", query)
        expected_fields = {
            "file_uuid",
            "original_name",
            "media_type",
            "stored_path",
            "byte_size",
            "content_sha256",
            "adoption_key",
            "source_kind",
            "status",
            "error_code",
            "error_message",
            "retry_count",
            "created_at",
            "updated_at",
        }
        self.assertTrue(expected_fields.issubset(set(query.split())))

        subgraph = self.read_json("hasura/subgraph.json")
        definitions = [item["definition"] for item in subgraph["objects"]]
        object_type = next(
            item for item in definitions
            if item.get("name") == "file_state" and "fields" in item
        )
        field_types = {field["name"]: field["type"] for field in object_type["fields"]}
        self.assertEqual(set(field_types), expected_fields)
        self.assertEqual(field_types["byte_size"], "Int")
        self.assertEqual(field_types["retry_count"], "Int")

        permissions = next(
            item for item in definitions if item.get("typeName") == "file_state"
        )
        self.assertEqual(
            set(permissions["permissions"][0]["output"]["allowedFields"]),
            expected_fields,
        )

    def test_resource_indexes_current_table_and_row_projections(self):
        index = self.read_json("index.json")
        view_ids = {view["id"] for view in index["storage"]["views"]}
        query_ids = {query["id"] for query in index["queries"]}
        self.assertTrue(
            {"extracted_tables_current", "extracted_rows_current"}.issubset(view_ids)
        )
        self.assertTrue(
            {"extracted_tables_current", "extracted_rows_current"}.issubset(query_ids)
        )
        tables_query = (RESOURCE_ROOT / "graphql/extracted-tables-current.graphql").read_text()
        rows_query = (RESOURCE_ROOT / "graphql/extracted-rows-current.graphql").read_text()
        self.assertIn("container_order: desc", tables_query)
        self.assertIn("row_order: asc", rows_query)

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

    def test_file_state_uses_latest_events_with_deterministic_ties(self):
        connection = sqlite3.connect(":memory:")
        connection.execute(
            """CREATE TABLE file_events (
                uuid TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                file_uuid TEXT NOT NULL, field TEXT NOT NULL, value TEXT
            )"""
        )
        events = [
            ("e1", "2026-01-01T00:00:00Z", "file-a", "original_name", "receipt.pdf"),
            ("e2", "2026-01-01T00:00:00Z", "file-a", "media_type", "application/pdf"),
            ("e3", "2026-01-01T00:00:00Z", "file-a", "stored_path", "incoming/file-a.pdf"),
            ("e4", "2026-01-01T00:00:00Z", "file-a", "byte_size", "1048576"),
            ("e5", "2026-01-01T00:00:00Z", "file-a", "content_sha256", "a" * 64),
            ("e6", "2026-01-01T00:00:00Z", "file-a", "adoption_key", "share:item-1"),
            ("e7", "2026-01-01T00:00:00Z", "file-a", "source_kind", "share_extension"),
            ("e8", "2026-01-01T00:00:01Z", "file-a", "status", "received"),
            ("e9", "2026-01-01T00:00:02Z", "file-a", "status", "queued"),
            ("e10", "2026-01-01T00:00:03Z", "file-a", "status", "processing"),
            ("e11", "2026-01-01T00:00:04Z", "file-a", "status", "failed"),
            ("e12", "2026-01-01T00:00:04Z", "file-a", "error_code", "ocr_failed"),
            ("e13", "2026-01-01T00:00:04Z", "file-a", "error_message", "OCR failed"),
            ("e14", "2026-01-01T00:00:04Z", "file-a", "retry_count", "0"),
            ("e15", "2026-01-01T00:00:05Z", "file-a", "retry_count", "1"),
            ("e16", "2026-01-01T00:00:05Z", "file-a", "error_code", None),
            ("e17", "2026-01-01T00:00:05Z", "file-a", "error_message", None),
            ("e18", "2026-01-01T00:00:05Z", "file-a", "status", "processing"),
            ("e19", "2026-01-01T00:00:06Z", "file-a", "status", "failed"),
            ("e20", "2026-01-01T00:00:06Z", "file-a", "status", "completed"),
            ("e21", "2026-01-02T00:00:00Z", "file-b", "original_name", "photo.jpg"),
            ("e22", "2026-01-02T00:00:01Z", "file-b", "status", "received"),
        ]
        connection.executemany("INSERT INTO file_events VALUES (?, ?, ?, ?, ?)", events)
        history_sql = (RESOURCE_ROOT / "storage/file-event-history.sql").read_text()
        state_sql = (RESOURCE_ROOT / "storage/file-state.sql").read_text()
        connection.execute(f"CREATE VIEW file_event_history AS {history_sql}")
        connection.execute(f"CREATE VIEW file_state AS {state_sql}")
        self.assertEqual(
            connection.execute("SELECT count(*) FROM file_event_history").fetchone()[0],
            len(events),
        )
        states = connection.execute(
            "SELECT file_uuid, original_name, media_type, stored_path, byte_size, "
            "content_sha256, adoption_key, source_kind, status, error_code, "
            "error_message, retry_count FROM file_state ORDER BY created_at DESC"
        ).fetchall()
        self.assertEqual(states[0], (
            "file-b", "photo.jpg", None, None, None, None, None, None,
            "received", None, None, None,
        ))
        self.assertEqual(states[1], (
            "file-a", "receipt.pdf", "application/pdf", "incoming/file-a.pdf",
            1048576, "a" * 64, "share:item-1", "share_extension", "completed",
            None, None, 1,
        ))

    def test_table_and_row_views_count_only_visible_current_records(self):
        connection = sqlite3.connect(":memory:")
        connection.execute(
            """CREATE TABLE extracted_field_events (
                uuid TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                container_uuid TEXT NOT NULL, record_uuid TEXT NOT NULL,
                field TEXT NOT NULL, value TEXT
            )"""
        )
        events = [
            ("e1", "2026-01-01T00:00:00Z", "table-old", "row-a", "product", "Tea"),
            ("e2", "2026-01-01T00:00:01Z", "table-old", "row-a", "price", "3"),
            ("e3", "2026-01-02T00:00:00Z", "table-new", "row-b", "product", "Coffee"),
            ("e4", "2026-01-02T00:00:01Z", "table-new", "row-c", "product", "Cake"),
            ("e5", "2026-01-02T00:00:02Z", "table-new", "row-c", "deleted", "1"),
            ("e6", "2026-01-02T00:00:02Z", "table-new", "row-b", "product", None),
            ("e7", "2026-01-02T00:00:02Z", "table-new", "row-b", "product", "Coffee 2"),
        ]
        connection.executemany(
            "INSERT INTO extracted_field_events VALUES (?, ?, ?, ?, ?, ?)", events
        )
        for view_name, file_name in (
            ("extracted_fields_current", "extracted-fields-current.sql"),
            ("extracted_rows_current", "extracted-rows-current.sql"),
            ("extracted_tables_current", "extracted-tables-current.sql"),
        ):
            sql = (RESOURCE_ROOT / f"storage/{file_name}").read_text()
            connection.execute(f"CREATE VIEW {view_name} AS {sql}")
        tables = connection.execute(
            "SELECT container_uuid, visible_row_count, field_count "
            "FROM extracted_tables_current ORDER BY container_order DESC"
        ).fetchall()
        self.assertEqual(
            tables, [("table-new", 1, 1), ("table-old", 1, 2)]
        )
        rows = connection.execute(
            "SELECT container_uuid, record_uuid, row_order "
            "FROM extracted_rows_current ORDER BY container_order DESC, row_order"
        ).fetchall()
        self.assertEqual(rows, [("table-new", "row-b", 3), ("table-old", "row-a", 1)])
        current = connection.execute(
            "SELECT value FROM extracted_fields_current "
            "WHERE container_uuid = 'table-new' AND record_uuid = 'row-b' AND field = 'product'"
        ).fetchone()
        self.assertEqual(current, ("Coffee 2",))


if __name__ == "__main__":
    unittest.main()
