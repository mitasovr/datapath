import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))

from validation import validate_project
from scripts.sqlite_test_support import model_sql


class ValidationTest(unittest.TestCase):
    def write_json(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def create_project(self, root):
        project = root / ".datapath"
        self.write_json(project / "project.json", {
            "version": 1,
            "id": "test-project",
            "defaultResource": "main",
            "resources": [{"path": "resources/main", "prefix": "main"}],
        })
        resource = project / "resources/main"
        self.write_json(resource / "index.json", {
            "version": 1,
            "id": "main",
            "entrypoint": {"interface": "main"},
            "interfaces": [{"id": "main", "file": "ui/main.json"}],
            "queries": [],

        })
        self.write_json(resource / "ui/main.json", {
            "root": "main",
            "elements": {
                "main": {"type": "Main", "props": {}, "children": []},
            },
        })
        return project

    def test_project_resources_can_link_to_another_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            project = self.create_project(root)
            manifest_path = project / "project.json"
            manifest = json.loads(manifest_path.read_text())
            linked = root / "shared/main"
            linked.parent.mkdir()
            (project / "resources/main").rename(linked)

            for reference in ("../shared/main", str(linked)):
                with self.subTest(reference=reference):
                    manifest["resources"][0]["path"] = reference
                    self.write_json(manifest_path, manifest)
                    self.assertEqual(validate_project(project).errors, 0)

            index_path = linked / "index.json"
            index = json.loads(index_path.read_text())
            (linked / "ui/main.json").rename(linked.parent / "outside.json")
            index["interfaces"][0]["file"] = "../outside.json"
            self.write_json(index_path, index)
            report = validate_project(project)
            self.assertIn("DP004", {item.code for item in report.diagnostics})

    def test_accepts_minimal_project(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = validate_project(self.create_project(Path(temporary)))
            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_validates_inline_data_type_without_a_static_view_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index_path = resource / "index.json"
            index = json.loads(index_path.read_text())
            storage = {"driver": "sqlite", "path": "main.sqlite"}
            index["storage"] = storage
            dbt_project = resource / "dbt/dbt_project.yml"
            dbt_project.parent.mkdir()
            dbt_project.write_text("name: main\nversion: '1.0'\nconfig-version: 2\n")
            self.write_json(resource / "schema.json", {"type": "object"})
            event = {"type": "event", "table": "events", "schema": "schema.json",
                     "writeCheck": "violations"}
            index["dataTypes"] = [event]
            self.write_json(index_path, index)
            report = validate_project(project)
            self.assertEqual(report.errors, 0, report.diagnostics)

            for data_types in [
                ["event.json"],
                [dict(event, writeCheck="invalid identifier")],
                [dict(event, schema="../schema.json")],
                [event, event],
            ]:
                with self.subTest(data_types=data_types):
                    self.write_json(index_path, dict(index, dataTypes=data_types))
                    self.assertGreater(validate_project(project).errors, 0)

            dbt_project.unlink()
            self.write_json(index_path, index)
            self.assertTrue(any("dbt/dbt_project.yml" in diagnostic.message
                                for diagnostic in validate_project(project).diagnostics))
            dbt_project.write_text("name: main\nversion: '1.0'\nconfig-version: 2\n")
            self.write_json(index_path, dict(index, storage=dict(storage, views=[])))
            self.assertGreater(validate_project(project).errors, 0)

    def test_validates_extraction_format_file_references(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["extractionFormats"] = [{
                "id": "statement",
                "file": "formats/statement.yaml",
                "schema": "schemas/statement.json",
                "metadata": "formats/metadata.json",
                "fixtures": [{
                    "id": "statement_page_1",
                    "input": "formats/layout.json",
                    "expected": "formats/expected.json",
                }],
            }]
            self.write_json(resource / "index.json", index)
            format_path = resource / "formats/statement.yaml"
            format_path.parent.mkdir(parents=True)
            format_path.write_text("version: 0\n")
            self.write_json(resource / "schemas/statement.json", {"type": "array"})
            self.write_json(resource / "formats/metadata.json", {"version": 1})
            self.write_json(resource / "formats/layout.json", {"version": 0})
            self.write_json(resource / "formats/expected.json", [])

            report = validate_project(project)
            self.assertEqual(report.errors, 0, report.diagnostics)

            index["extractionFormats"][0]["file"] = "../escaped.yaml"
            self.write_json(resource / "index.json", index)
            report = validate_project(project)
            self.assertGreater(report.errors, 0)

            index["extractionFormats"][0]["file"] = "formats/statement.yaml"
            index["extractionFormats"][0]["schema"] = "schemas/missing.json"
            self.write_json(resource / "index.json", index)
            report = validate_project(project)
            self.assertGreater(report.errors, 0)

            index["extractionFormats"] = [
                {
                    "id": "statement",
                    "file": "formats/statement.yaml",
                    "schema": "schemas/statement.json",
                },
                {
                    "id": "statement",
                    "file": "formats/statement.yaml",
                    "schema": "schemas/statement.json",
                },
            ]
            self.write_json(resource / "index.json", index)
            report = validate_project(project)
            self.assertGreater(report.errors, 0)

    def test_validates_semantic_source_format_references(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["sourceFormats"] = [{
                "id": "statement",
                "file": "formats/statement.json",
            }]
            self.write_json(resource / "index.json", index)
            self.write_json(resource / "formats/statement.json", {
                "id": "statement",
                "version": "1.0.0",
                "tables": [],
            })
            self.assertEqual(validate_project(project).errors, 0)

            index["sourceFormats"][0]["file"] = "../escaped.json"
            self.write_json(resource / "index.json", index)
            self.assertGreater(validate_project(project).errors, 0)

    def test_repository_project_is_ready_for_single_project_routing(self):
        project = CLI.parents[1] / ".datapath"
        manifest = json.loads((project / "project.json").read_text())

        self.assertEqual(manifest["defaultResource"], "main")
        self.assertEqual(
            {
                Path(entry["path"]).name: entry["prefix"]
                for entry in manifest["resources"]
            },
            {"main": "main", "incoming_files": "incoming-files"},
        )
        main_resource = project / "resources/main"
        main_index = json.loads((main_resource / "index.json").read_text())
        self.assertEqual(main_index["routing"], {"file": "routes.json"})
        routes = json.loads((main_resource / "routes.json").read_text())
        self.assertEqual(set(routes["root"]["search"]), {"interval", "status", "task", "detail"})
        declarations = [
            project / "resources/main/ui/main.json",
            project / "resources/incoming_files/ui/incoming-files.json",
            CLI.parents[1] / "examples/ui-vega/.datapath/resources/dashboard/ui/dashboard.json",
            CLI.parents[1] / "examples/ui-vega/.datapath/resources/banking/ui/banking.json",
            CLI.parents[1] / "examples/ui-vega/.datapath/resources/todos/ui/layout.json",
            CLI.parents[1] / "examples/ui-vega/.datapath/resources/todos/ui/todos.json",
        ]
        for declaration in declarations:
            ui = json.loads(declaration.read_text())
            elements = ui["elements"]
            sidebar = next(
                element for element in elements.values()
                if element["type"] == "Sidebar"
            )
            navigation = elements[sidebar["children"][0]]
            resources_group = elements[navigation["children"][-1]]
            self.assertEqual(resources_group["type"], "NavigationGroup", declaration)
            self.assertEqual(resources_group["props"]["label"], "Available resources", declaration)
            catalog = elements[resources_group["children"][0]]
            self.assertEqual(catalog["type"], "ForEach", declaration)
            self.assertEqual(catalog["props"]["items"], {"$context": ["resources"]}, declaration)
            item_types = [elements[child]["type"] for child in catalog["children"]]
            self.assertEqual(item_types, ["Text", "NavigationItem"], declaration)
            open_item = elements[catalog["children"][1]]
            self.assertEqual(
                open_item["props"]["action"]["to"]["resource"],
                {"$context": [catalog["props"]["as"], "id"]},
                declaration,
            )

        runtime_source = (
            CLI.parents[1] / "runtime/frontend/packages/ui-runtime/src/index.tsx"
        ).read_text()
        self.assertNotIn("Available resources", runtime_source)

        report = validate_project(project)
        self.assertEqual(report.errors, 0, report.diagnostics)

    def test_banking_source_instance_declarations_keep_identity_out_of_file_format(self):
        resource = CLI.parents[1] / "examples/ui-vega/.datapath/resources/banking"
        index = json.loads((resource / "index.json").read_text())
        data_types = {entry["type"]: entry for entry in index["dataTypes"]}
        self.assertIn("bank_source_instance", data_types)
        self.assertEqual(index["routing"], {"file": "routes.json"})
        self.assertIn("source_import_history", {query["id"] for query in index["queries"]})
        import_type = data_types["bank_statement_import"]
        self.assertEqual(import_type["sourceInstance"], {
            "type": "bank_source_instance",
            "idField": "source_instance_id",
            "snapshotFields": {
                "provider_id": "provider_id",
                "subject_id": "subject_id",
            },
        })

        import_schema = json.loads(
            (resource / "schemas/bank-statement-import.schema.json").read_text()
        )
        for field in ("source_instance_id", "provider_id", "subject_id"):
            self.assertIn(field, import_schema["properties"])
        self.assertNotIn("provider_id", import_schema["required"])
        self.assertNotIn("subject_id", import_schema["required"])

        mapping = json.loads(
            (resource / "mappings/bulgarian-statement-transactions.json").read_text()
        )
        self.assertEqual(mapping["status"], "needs_confirmation")
        self.assertEqual(
            {diagnostic["code"] for diagnostic in mapping["diagnostics"]},
            {"SUBJECT_REQUIRED", "PROVIDER_REQUIRED"},
        )

        view = model_sql(resource, "bulgarian_statement_transactions_v1")
        self.assertIn("imports.subject_id,", view)
        self.assertIn("imports.provider_id,", view)
        self.assertRegex(view, r"\n  subject_id,\n  provider_id,")
        self.assertNotIn("NULL AS subject_id", view)
        self.assertNotIn("NULL AS provider_id", view)

    def test_banking_transactions_ui_reads_only_the_published_stable_contract(self):
        resource = CLI.parents[1] / "examples/ui-vega/.datapath/resources/banking"
        index = json.loads((resource / "index.json").read_text())

        self.assertIn(
            {"id": "transactions", "file": "ui/transactions.json"},
            index["interfaces"],
        )
        self.assertIn(
            {"id": "transactions", "file": "graphql/transactions.graphql"},
            index["queries"],
        )
        subgraph = json.loads((resource / "hasura/subgraph.json").read_text())
        connector = next(
            item["definition"] for item in subgraph["objects"] if item["kind"] == "DataConnectorLink"
        )
        fields = connector["schema"]["schema"]["object_types"]["transactions_current"]["fields"]
        for field, scalar in (("rule_matches", "json"), ("group_tag_ids", "text")):
            self.assertEqual(fields[field]["type"], {
                "type": "array", "element_type": {"type": "named", "name": scalar},
            })

        routes = json.loads((resource / "routes.json").read_text())
        transaction_route = next(
            route for route in routes["root"]["children"]
            if route["id"] == "transactions"
        )
        self.assertEqual(
            {key: transaction_route[key] for key in ("id", "path", "interface")},
            {"id": "transactions", "path": "transactions", "interface": "transactions"},
        )

        ui = json.loads((resource / "ui/transactions.json").read_text())
        table = ui["elements"]["query"]
        self.assertEqual(table["props"]["queryId"], "transactions")
        self.assertEqual(
            table["props"]["resultSelector"],
            ["data", "banking__sources__transactions"],
        )
        fields = {child.removeprefix("cell-") for child in ui["elements"]["row"]["children"]}
        self.assertEqual(
            fields,
            {"occurred_at", "value", "currency", "description", "merchant", "tags", "provider_id", "subject_id", "unique_key", "source_unique_key", "transaction_type", "source_files"},
        )

        query = (resource / "graphql/transactions.graphql").read_text()
        view = model_sql(resource, "transactions_tagged")
        self.assertIn("transactions_stable", view)
        self.assertNotIn("published_transactions", view)
        for private_field in ("payload_json", "provenance"):
            self.assertNotIn(private_field, query)

        source_ui = json.loads((resource / "ui/source.json").read_text())
        import_children = source_ui["elements"]["import-form"]["children"]
        import_names = {
            source_ui["elements"][element]["props"].get("name")
            for element in import_children
        }
        self.assertIn("source_instance_id", import_names)
        self.assertNotIn("provider_id", import_names)
        self.assertNotIn("subject_id", import_names)
        self.assertIn("history", source_ui["elements"]["content"]["children"])
        history = source_ui["elements"]["history"]
        self.assertEqual(history["props"]["queryId"], "source_import_history")
        self.assertEqual(
            history["props"]["variables"]["sourceId"],
            {"$context": ["source", "uuid"]},
        )

    def test_banking_uploads_offer_delimited_files_supported_by_the_runtime(self):
        resource = CLI.parents[1] / "examples/ui-vega/.datapath/resources/banking"
        for name in ("banking.json", "source.json"):
            with self.subTest(interface=name):
                elements = json.loads((resource / "ui" / name).read_text())["elements"]
                file = next(element for element in elements.values() if element["type"] == "FileInput")
                self.assertTrue({".csv", ".tsv", ".xls", ".xlsx", ".pdf"} <= set(file["props"]["accept"].split(",")))
                self.assertFalse(file["props"].get("multiple", False))

    def test_icard_mapping_extracts_merchant_without_changing_description(self):
        resource = CLI.parents[1] / "examples/ui-vega/.datapath/resources/banking"
        declaration = json.loads(
            (resource / "mappings/bulgarian-statement-transactions.json").read_text()
        )
        merchant_field = next(
            field for field in declaration["fields"]
            if field["target"] == "merchant"
        )
        self.assertEqual(merchant_field["sources"], ["transactionType", "description"])
        mapping_sql = model_sql(resource, "bulgarian_statement_transactions_v1")
        connection = sqlite3.connect(":memory:")
        connection.execute(
            "CREATE VIEW bank_statement_sofia_times AS "
            + model_sql(resource, "bank_statement_sofia_times")
        )
        connection.execute(
            """CREATE TABLE bank_statement_imports (
                uuid TEXT,
                source_instance_id TEXT,
                provider_id TEXT,
                subject_id TEXT,
                tables TEXT,
                statement_times TEXT
            )"""
        )
        pos_description = (
            "*1234, Example Transit  SAMPLE CITY         BGR, -2.00 EUR"
        )
        rows = [
            {
                "occurredAt": "30.10.2026 06:46",
                "transactionType": "POS Payment",
                "description": pos_description,
                "details": "synthetic-details",
                "debit": 2,
                "debitCurrency": "EUR",
                "_datapath": {
                    "sourceFileSha256": "a" * 64,
                    "sourceTableId": "statement",
                    "physicalRowIndex": 1,
                },
            },
            {
                "occurredAt": "30.10.2026 07:46",
                "transactionType": "Bank Transfer",
                "description": "Synthetic transfer reference",
                "details": "synthetic-details",
                "credit": 10,
                "creditCurrency": "EUR",
                "_datapath": {
                    "sourceFileSha256": "a" * 64,
                    "sourceTableId": "statement",
                    "physicalRowIndex": 2,
                },
            },
        ]
        connection.execute(
            """INSERT INTO bank_statement_imports
               (uuid, source_instance_id, provider_id, subject_id, tables)
               VALUES (?, ?, ?, ?, ?)""",
            ("import-1", "source-1", "icard", "person-1", json.dumps(rows)),
        )

        mapped = connection.execute(mapping_sql).fetchall()
        columns = [item[0] for item in connection.execute(mapping_sql).description]
        result = [dict(zip(columns, row)) for row in mapped]

        self.assertEqual(result[0]["merchant"], "Example Transit  SAMPLE CITY         BGR")
        self.assertEqual(result[0]["description"], pos_description)
        self.assertEqual(result[0]["transaction_type"], "POS Payment")
        self.assertIsNone(result[0]["source_unique_key"])
        self.assertIsNone(result[1]["merchant"])
        self.assertEqual(len(result), 2)

        for kind, description, expected in [
            ("Fee", "*1234, ATM cash withdrawal, -2.00 EUR", "ATM cash withdrawal"),
            ("Cash withdrawal", "*1234, EXAMPLE_ATM1234       SAMPLE CITY  BGR, -100.00 EUR", "EXAMPLE_ATM1234       SAMPLE CITY  BGR"),
            ("Online payment", "Purchase at*1234, example.com/shop   SAMPLE CITY  BGR, 5.00 EUR", "Purchase at*1234, example.com/shop   SAMPLE CITY  BGR"),
            ("Refund", "Refund from card, EXAMPLE SHOP   SAMPLE CITY  BGR, 5.00 EUR", "Refund from card, EXAMPLE SHOP   SAMPLE CITY  BGR"),
            ("Online payment", "*9435, Revolut**4516* Dublin IRL, -10.00 EUR", "Revolut**4516* Dublin IRL"),
            ("Online payment", "*9435, SumUp *EBAG.BG Sofiia BGR, -41.44 EUR", "SumUp *EBAG.BG Sofiia BGR"),
            ("Online payment", "*9435, Spotify P47B68FFB2 Stockholm SWE, -9.97 EUR", "Spotify P47B68FFB2 Stockholm SWE"),
            ("POS Payment", "*6940, BILLA 253 07 SOFIA BGR, -13.96 EUR", "BILLA 253 07 SOFIA BGR"),
            ("POS Payment", "*6940, BAUHAUS-440 SOFIA BGR, -15.35 EUR", "BAUHAUS-440 SOFIA BGR"),
            ("POS Payment", '*1234, SHOP "Quoted", branch, -2.00 EUR', 'SHOP "Quoted", branch'),
            ("POS Payment", "*1234,\tSHOP, -2.00 EUR", "SHOP"),
            ("POS Payment", "*1234, SHOP", "SHOP"),
            ("POS Payment", "*1234, SHOP,", "SHOP,"),
            ("Utility Bills", "Example utility, -10.00 EUR", "Example utility"),
            ("Internal Transfer", "Synthetic recipient, 10.00 EUR", None),
            ("Received bank transfer", "Synthetic sender, 10.00 EUR", None),
            ("Balance transfer", "Synthetic balance", None),
        ]:
            with self.subTest(kind=kind):
                candidate = dict(rows[0], transactionType=kind, description=description)
                connection.execute("UPDATE bank_statement_imports SET tables = ?", (json.dumps([candidate]),))
                mapped = dict(zip(columns, connection.execute(mapping_sql).fetchone()))
                self.assertEqual(mapped["merchant"], expected)
                self.assertEqual(mapped["description"], description)
        connection.execute("UPDATE bank_statement_imports SET tables = ?", (json.dumps(rows),))

        for details, expected in [
            ("CAPOS0123456ABCD, 1.0000, *1234, -2.00 EUR, 0.00 EUR", "CAPOS0123456ABCD"),
            (" CACNP0123456ABCD , 1.0000", "CACNP0123456ABCD"),
            ("CAATM0G12345ABCD, 1.0000", "CAATM0G12345ABCD"),
            ("CARFD0123456ABCD, 1.0000", "CARFD0123456ABCD"),
            ("MTIPS0123456ABCD, synthetic", "MTIPS0123456ABCD"),
            ("MTIPR0123456ABCD, synthetic", "MTIPR0123456ABCD"),
            ("MTBTS0123456ABC, synthetic", "MTBTS0123456ABC"),
            ("MTBTR0123456ABCD, synthetic", "MTBTR0123456ABCD"),
            ("MTSPPS123456ABCD, synthetic", "MTSPPS123456ABCD"),
            ("MTSPUS123456ABCD, synthetic", "MTSPUS123456ABCD"),
            ("-65.22 EUR, 0.00 EUR", None),
            ("UNKNOWN123456789, synthetic", None),
            ("CAPOS-short, synthetic", None),
            ("CAPOS0123456ABC!, synthetic", None),
            ("capos0123456abcd, synthetic", None),
            ("", None),
            (None, None),
        ]:
            with self.subTest(details=details):
                candidate = dict(rows[0], details=details)
                connection.execute("UPDATE bank_statement_imports SET tables = ?", (json.dumps([candidate]),))
                mapped = dict(zip(columns, connection.execute(mapping_sql).fetchone()))
                self.assertEqual(mapped["source_unique_key"], expected)
                self.assertEqual(mapped["details"], details)
        connection.execute("UPDATE bank_statement_imports SET tables = ?", (json.dumps(rows),))

        # GraphQL reads the accepted publication; changing staging SQL
        # must not change the published merchant until another publication.
        rows.append(dict(rows[0], _datapath=dict(rows[0]["_datapath"], physicalRowIndex=3)))
        connection.execute("UPDATE bank_statement_imports SET tables = ?", (json.dumps(rows),))
        connection.execute("CREATE VIEW bulgarian_statement_transactions_v1 AS " + mapping_sql)
        connection.execute(
            "CREATE TABLE published_transactions(subject_id TEXT, provider_id TEXT, "
            "occurred_at TEXT, value REAL, currency TEXT, unique_key TEXT, merchant TEXT, payload_json TEXT)"
        )
        def publish_fixture_rows(import_id):
            for row in connection.execute(
                "SELECT * FROM bulgarian_statement_transactions_v1 WHERE id = ?", (import_id,),
            ):
                mapped = dict(zip(columns, row))
                connection.execute("INSERT INTO published_transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (
                    *(mapped[k] for k in ("subject_id", "provider_id", "occurred_at", "value", "currency", "unique_key", "merchant")),
                    json.dumps(mapped),
                ))

        publish_fixture_rows("import-1")
        connection.execute("CREATE VIEW transactions_stable AS " + model_sql(resource, "transactions_stable"))
        connection.executescript("""
            CREATE TABLE tag_events(uuid, created_at, tag_id, field, value);
            CREATE TABLE tag_rule_events(uuid, created_at, rule_id, pattern, tag_id, provider_id, deleted, match_field);
            CREATE TABLE tag_link_events(uuid, created_at, link_id, child_tag_id, parent_tag_id, deleted);
            CREATE TABLE transaction_file_labels(provider_id, subject_id, unique_key, source_files);
        """)
        for name in ("tags_current", "tag_rules_current", "tag_links_current",
                     "transaction_tag_assignments", "transactions_tagged"):
            connection.execute(f"CREATE VIEW {name} AS " + model_sql(resource, name))
        self.assertEqual(connection.execute("SELECT count(*) FROM transactions_tagged").fetchone()[0], 3)
        self.assertEqual(connection.execute("SELECT count(*) FROM transactions_tagged WHERE merchant = ?", (result[0]["merchant"],)).fetchone()[0], 2)
        before = connection.execute("SELECT tables FROM bank_statement_imports ORDER BY uuid").fetchall()
        connection.execute("DROP VIEW bulgarian_statement_transactions_v1")
        connection.execute("CREATE VIEW bulgarian_statement_transactions_v1 AS " + mapping_sql.replace("END AS merchant", "END || ' updated' AS merchant"))
        self.assertEqual(connection.execute("SELECT count(*) FROM transactions_tagged WHERE merchant = ?", (result[0]["merchant"] + ' updated',)).fetchone()[0], 0)
        self.assertEqual(connection.execute("SELECT tables FROM bank_statement_imports ORDER BY uuid").fetchall(), before)
        for import_id, provider, subject in [
            ("import-3", "icard", "person-2"),
            ("import-4", "another-bank", "person-1"),
        ]:
            connection.execute(
                """INSERT INTO bank_statement_imports
                   (uuid, source_instance_id, provider_id, subject_id, tables)
                   VALUES (?, ?, ?, ?, ?)""",
                (import_id, import_id, provider, subject, json.dumps(rows)),
            )
        self.assertEqual(connection.execute("SELECT count(*) FROM transactions_tagged").fetchone()[0], 3)
        publish_fixture_rows("import-3")
        publish_fixture_rows("import-4")
        self.assertEqual(connection.execute("SELECT count(*) FROM transactions_tagged").fetchone()[0], 9)

    def test_gateway_keeps_project_redirects_on_the_public_origin(self):
        nginx = (
            CLI.parents[1] / "runtime/frontend/apps/web/nginx.conf"
        ).read_text()

        self.assertIn("absolute_redirect off;", nginx)

    def test_gateway_proxies_processing_attention_to_form_api(self):
        nginx = (
            CLI.parents[1] / "runtime/frontend/apps/web/nginx.conf"
        ).read_text()

        self.assertIn("location = /api/processing/attention {", nginx)
        self.assertIn(
            "proxy_pass http://form-api:3000/api/processing/attention;",
            nginx,
        )
        self.assertIn("location = /api/processing/context {", nginx)
        self.assertIn(
            "proxy_pass http://form-api:3000/api/processing/context;",
            nginx,
        )
        self.assertIn("location = /api/processing/resume {", nginx)
        self.assertIn(
            "proxy_pass http://form-api:3000/api/processing/resume;",
            nginx,
        )

    def test_requires_a_known_default_resource(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            manifest = json.loads((project / "project.json").read_text())

            manifest.pop("defaultResource")
            self.write_json(project / "project.json", manifest)
            report = validate_project(project)
            self.assertTrue(
                any("defaultResource" in item.message for item in report.diagnostics),
                report.diagnostics,
            )

            manifest["defaultResource"] = "missing"
            self.write_json(project / "project.json", manifest)
            report = validate_project(project)
            self.assertTrue(
                any("unknown resource" in item.message for item in report.diagnostics),
                report.diagnostics,
            )

    def test_requires_unique_resource_prefixes(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            manifest = json.loads((project / "project.json").read_text())

            manifest["resources"][0].pop("prefix")
            self.write_json(project / "project.json", manifest)
            report = validate_project(project)
            self.assertTrue(
                any("prefix" in item.message for item in report.diagnostics),
                report.diagnostics,
            )

            manifest["resources"] = [
                {"path": "resources/main", "prefix": "shared"},
                {"path": "resources/other", "prefix": "shared"},
            ]
            other = project / "resources/other"
            self.write_json(other / "index.json", {
                "version": 1,
                "id": "other",
                "entrypoint": {"interface": "main"},
                "interfaces": [{"id": "main", "file": "ui/main.json"}],
                "queries": [],

            })
            self.write_json(other / "ui/main.json", {
                "root": "main",
                "elements": {
                    "main": {"type": "Main", "props": {}, "children": []},
                },
            })
            self.write_json(project / "project.json", manifest)

            report = validate_project(project)

            self.assertTrue(
                any("Duplicate resource prefix" in item.message for item in report.diagnostics),
                report.diagnostics,
            )

    def test_rejects_overlapping_and_reserved_resource_prefixes(self):
        cases = [
            ("reserved", "api", "Reserved resource prefix"),
            ("reserved descendant", "runtime/assets", "Reserved resource prefix"),
            ("overlap", "main/admin", "Overlapping resource prefixes"),
        ]
        for name, other_prefix, expected in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                project = self.create_project(Path(temporary))
                manifest = json.loads((project / "project.json").read_text())
                manifest["resources"].append({
                    "path": "resources/other",
                    "prefix": other_prefix,
                })
                other = project / "resources/other"
                self.write_json(other / "index.json", {
                    "version": 1,
                    "id": "other",
                    "entrypoint": {"interface": "main"},
                    "interfaces": [{"id": "main", "file": "ui/main.json"}],
                    "queries": [],

                })
                self.write_json(other / "ui/main.json", {
                    "root": "main",
                    "elements": {
                        "main": {"type": "Main", "props": {}, "children": []},
                    },
                })
                self.write_json(project / "project.json", manifest)

                report = validate_project(project)

                self.assertTrue(
                    any(expected in item.message for item in report.diagnostics),
                    report.diagnostics,
                )

    def test_accepts_an_absolute_external_resource_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.create_project(root)
            external = root / "external-resource"
            self.write_json(external / "index.json", {
                "version": 1,
                "id": "external",
                "entrypoint": {"interface": "main"},
                "interfaces": [{"id": "main", "file": "ui/main.json"}],
                "queries": [],

            })
            self.write_json(external / "ui/main.json", {
                "root": "main",
                "elements": {
                    "main": {"type": "Main", "props": {}, "children": []},
                },
            })
            manifest = json.loads((project / "project.json").read_text())
            manifest["resources"].append({
                "path": str(external),
                "prefix": "external",
            })
            self.write_json(project / "project.json", manifest)

            report = validate_project(project)

            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_accepts_project_and_resource_data_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            manifest = json.loads((project / "project.json").read_text())
            manifest["data"] = {"path": "../project-data"}
            manifest["resources"][0]["data"] = {"path": "/var/tmp/main-data"}
            self.write_json(project / "project.json", manifest)

            report = validate_project(project)

            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_rejects_invalid_project_and_resource_data_declarations(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            manifest = json.loads((project / "project.json").read_text())
            manifest["data"] = {"path": ""}
            manifest["resources"][0]["data"] = {"unexpected": "value"}
            self.write_json(project / "project.json", manifest)

            report = validate_project(project)
            messages = "\n".join(item.message for item in report.diagnostics).lower()

            self.assertIn("project data", messages)
            self.assertIn("resource data", messages)

    def test_reports_broken_ui_reference_with_stable_code(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            ui = project / "resources/main/ui/main.json"
            value = json.loads(ui.read_text())
            value["elements"]["main"]["children"] = ["missing"]
            ui.write_text(json.dumps(value))

            report = validate_project(project)

            self.assertIn("DP024", [item.code for item in report.diagnostics])

    def test_rejects_action_reference_scope_not_declared_by_component_prop(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            ui = project / "resources/main/ui/main.json"
            value = json.loads(ui.read_text())
            value["elements"]["main"]["children"] = ["navigation"]
            value["elements"]["navigation"] = {
                "type": "NavigationItem",
                "props": {
                    "label": "Details",
                    "action": {
                        "type": "navigate",
                        "to": {
                            "route": "details",
                            "params": {"todoId": {"$context": ["row", "uuid"]}},
                        },
                    },
                },
                "children": [],
            }
            ui.write_text(json.dumps(value))

            report = validate_project(project)

            errors = [item for item in report.diagnostics if item.code == "DP062"]
            self.assertEqual(len(errors), 1, report.diagnostics)
            self.assertIn("navigation", errors[0].message)
            self.assertIn("props.action.to.params.todoId.$context", errors[0].message)
            self.assertIn("row", errors[0].message)

    def test_accepts_table_browser_discovery_and_resource_query(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            self.write_json(project / "resources/main/ui/main.json", {
                "root": "discovery",
                "elements": {
                    "discovery": {
                        "type": "TableBrowserQuery",
                        "props": {"mode": "discover", "as": "resources"},
                        "children": ["query", "implicit-query", "navigation"],
                    },
                    "query": {
                        "type": "TableBrowserQuery",
                        "props": {
                            "mode": "query",
                            "resource": {"$context": ["parameters", "resource"]},
                            "table": {"$context": ["parameters", "table"]},
                            "variables": {"limit": 10},
                            "as": "records",
                        },
                        "children": [],
                    },
                    "implicit-query": {
                        "type": "TableBrowserQuery",
                        "props": {"mode": "query", "as": "records"},
                        "children": [],
                    },
                    "navigation": {
                        "type": "ActionButton",
                        "props": {"label": "Open", "action": {
                            "type": "navigate",
                            "to": {"route": "details", "params": {
                                "name": {"$context": ["resources", "first"]},
                            }},
                        }},
                        "children": [],
                    },
                },
            })
            report = validate_project(project)
            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_rejects_invalid_table_browser_query_modes_and_bindings(self):
        for props, expected in (
            ({}, "mode"),
            ({"mode": "unsupported"}, "mode"),
            ({"mode": "discover", "resource": "main"}, "resource"),
            ({"mode": "discover"}, "as"),
            ({"mode": "query", "resource": ""}, "resource"),
            ({"mode": "query", "resource": {}}, "resource"),
            ({"mode": "query", "resource": "main", "table": []}, "table"),
            ({"mode": "query", "resource": "main", "variables": []}, "variables"),
            ({"mode": "query", "resource": "main", "as": ""}, "as"),
        ):
            with self.subTest(props=props), tempfile.TemporaryDirectory() as temporary:
                project = self.create_project(Path(temporary))
                self.write_json(project / "resources/main/ui/main.json", {
                    "root": "query",
                    "elements": {
                        "query": {"type": "TableBrowserQuery", "props": props, "children": []},
                    },
                })
                report = validate_project(project)
                self.assertTrue(any(expected in item.message and item.code == "DP072"
                                    for item in report.diagnostics), report.diagnostics)

    def test_accepts_default_and_provider_table_browser_props(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            self.write_json(project / "resources/main/ui/main.json", {
                "root": "browser",
                "elements": {
                    "browser": {"type": "TableBrowser", "props": {}, "children": []},
                    "provider-browser": {
                        "type": "TableBrowser",
                        "props": {
                            "queryPrefix": "catalog", "browseRoute": "catalog-browser",
                            "tableAliases": {"archive": "archive_events"},
                            "recordKeyColumns": {"archive_events": "event_ref"},
                        },
                        "children": [],
                    },
                },
            })

            report = validate_project(project)

            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_rejects_obsolete_table_browser_journal_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            props = {"wideTableMap": {"events": "tasks"}, "journalTables": ["tasks"],
                     "wideRecordFields": {"events": "uuid"}, "catalogExcludedTables": ["archive"],
                     "eventFieldColumns": {"events": ["title"]}}
            self.write_json(project / "resources/main/ui/main.json", {
                "root": "browser", "elements": {
                    "browser": {"type": "TableBrowser", "props": props, "children": []},
                },
            })
            report = validate_project(project)
            for key in props:
                self.assertTrue(any(key in item.message for item in report.diagnostics), key)

    def test_rejects_invalid_physical_table_mapping(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            self.write_json(project / "resources/main/ui/main.json", {
                "root": "browser", "elements": {"browser": {
                    "type": "TableBrowser", "props": {"tableAliases": {"legacy": ""}, "recordKeyColumns": {"": "ref"}}, "children": [],
                }},
            })
            report = validate_project(project)
            self.assertTrue(any("tableAliases" in item.message for item in report.diagnostics))
            self.assertTrue(any("recordKeyColumns" in item.message for item in report.diagnostics))

    def test_rejects_empty_table_browser_query_prefix(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            self.write_json(project / "resources/main/ui/main.json", {
                "root": "browser",
                "elements": {
                    "browser": {
                        "type": "TableBrowser",
                        "props": {"queryPrefix": ""},
                        "children": [],
                    },
                },
            })

            report = validate_project(project)

            self.assertTrue(any("queryPrefix" in item.message for item in report.diagnostics))

    def test_accepts_open_row_fields_in_data_table_row_action(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["queries"] = [{"id": "tasks", "file": "graphql/tasks.graphql"}]
            self.write_json(resource / "index.json", index)
            query = resource / "graphql/tasks.graphql"
            query.parent.mkdir(parents=True, exist_ok=True)
            query.write_text("query Tasks { tasks { uuid } }")
            self.write_json(resource / "ui/main.json", {
                "root": "table",
                "elements": {
                    "table": {
                        "type": "DataTable",
                        "props": {
                            "source": "graphql",
                            "queryId": "tasks",
                            "endpoint": "/graphql",
                            "resultPath": ["data", "tasks"],
                            "columns": [{"field": "uuid", "label": "ID"}],
                            "rowAction": {
                                "type": "navigate",
                                "to": {
                                    "route": "details",
                                    "params": {
                                        "todoId": {"$context": ["row", "arbitrary_field"]},
                                    },
                                    "search": {
                                        "position": {"$context": ["rowIndex"]},
                                    },
                                },
                            },
                        },
                        "children": [],
                    },
                },
            })

            report = validate_project(project)

            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_rejects_graphql_variable_with_static_and_page_parameter_sources(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["queries"] = [{"id": "tasks", "file": "graphql/tasks.graphql"}]
            self.write_json(resource / "index.json", index)
            query = resource / "graphql/tasks.graphql"
            query.parent.mkdir(parents=True, exist_ok=True)
            query.write_text("query Tasks($interval: String) { tasks { uuid } }")
            self.write_json(resource / "ui/main.json", {
                "root": "table",
                "elements": {
                    "table": {
                        "type": "DataTable",
                        "props": {
                            "source": "graphql",
                            "queryId": "tasks",
                            "endpoint": "/graphql",
                            "variables": {"interval": "24h"},
                            "parameterBindings": {"interval": "interval"},
                            "resultPath": ["data", "tasks"],
                            "columns": [{"field": "uuid", "label": "ID"}],
                        },
                        "children": [],
                    },
                },
            })

            report = validate_project(project)

            self.assertTrue(
                any("interval" in item.message and "parameterBindings" in item.message
                    for item in report.diagnostics),
                report.diagnostics,
            )

    def test_accepts_update_search_action_with_search_context(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            ui = project / "resources/main/ui/main.json"
            value = json.loads(ui.read_text())
            value["elements"]["main"]["children"] = ["interval"]
            value["elements"]["interval"] = {
                "type": "NavigationItem",
                "props": {
                    "label": "Keep interval",
                    "action": {
                        "type": "updateSearch",
                        "set": {"interval": {"$context": ["search", "interval"]}},
                        "remove": ["obsolete"],
                        "history": "replace",
                    },
                },
                "children": [],
            }
            self.write_json(ui, value)

            report = validate_project(project)

            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_accepts_query_alias_in_descendant_form_action(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["queries"] = [{"id": "todo", "file": "graphql/todo.graphql"}]
            self.write_json(resource / "index.json", index)
            query = resource / "graphql/todo.graphql"
            query.parent.mkdir(parents=True, exist_ok=True)
            query.write_text("query Todo { todo { uuid title } }")
            self.write_json(resource / "ui/main.json", {
                "root": "query",
                "elements": {
                    "query": {
                        "type": "Query",
                        "props": {
                            "queryId": "todo",
                            "endpoint": "/graphql",
                            "resultSelector": ["data", "todo"],
                            "as": "todo",
                        },
                        "children": ["form"],
                    },
                    "form": {
                        "type": "Form",
                        "props": {
                            "ariaLabel": "Edit todo",
                            "endpoint": "/api/forms",
                            "onSuccess": {
                                "type": "navigate",
                                "to": {
                                    "route": "details",
                                    "params": {"todoId": {"$context": ["todo", "uuid"]}},
                                },
                            },
                        },
                        "children": [],
                    },
                },
            })

            report = validate_project(project)

            errors = [item for item in report.diagnostics if item.code == "DP062"]
            self.assertEqual(errors, [], report.diagnostics)

    def test_accepts_for_each_alias_in_descendant_action(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            self.write_json(resource / "ui/main.json", {
                "root": "items",
                "elements": {
                    "items": {
                        "type": "ForEach",
                        "props": {"items": [{"uuid": "one"}], "as": "item"},
                        "children": ["link"],
                    },
                    "link": {
                        "type": "NavigationItem",
                        "props": {
                            "label": "Details",
                            "action": {
                                "type": "navigate",
                                "to": {
                                    "route": "details",
                                    "params": {"itemId": {"$context": ["item", "uuid"]}},
                                },
                            },
                        },
                        "children": [],
                    },
                },
            })

            report = validate_project(project)

            errors = [item for item in report.diagnostics if item.code == "DP062"]
            self.assertEqual(errors, [], report.diagnostics)

    def test_reports_empty_and_unknown_action_reference_scopes(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            ui = project / "resources/main/ui/main.json"
            value = json.loads(ui.read_text())
            value["elements"]["main"]["children"] = ["navigation"]
            value["elements"]["navigation"] = {
                "type": "NavigationItem",
                "props": {
                    "label": "Details",
                    "action": {
                        "type": "navigate",
                        "to": {
                            "route": "details",
                            "params": {"empty": {"$context": []}},
                            "search": {"bad": {"$context": ["unknown", "value"]}},
                        },
                    },
                },
                "children": [],
            }
            ui.write_text(json.dumps(value))

            report = validate_project(project)

            errors = [item for item in report.diagnostics if item.code == "DP062"]
            self.assertEqual(len(errors), 2, report.diagnostics)
            messages = "\n".join(item.message for item in errors)
            self.assertIn("props.action.to.params.empty.$context", messages)
            self.assertIn("props.action.to.search.bad.$context", messages)
            self.assertIn("unknown", messages)

    def test_validates_cross_resource_dependencies_exports_and_mounts(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            project_manifest = json.loads((project / "project.json").read_text())
            project_manifest["resources"].append({
                "path": "resources/todos",
                "prefix": "todos",
            })
            self.write_json(project / "project.json", project_manifest)

            main = project / "resources/main"
            main_index = json.loads((main / "index.json").read_text())
            main_index["dependencies"] = [{"alias": "todos", "resource": "todos"}]
            main_index["routing"] = {"file": "routes.json"}
            self.write_json(main / "index.json", main_index)
            self.write_json(main / "routes.json", {
                "version": 1,
                "root": {
                    "id": "root",
                    "interface": "main",
                    "children": [{
                        "id": "todosMount",
                        "path": "todos",
                        "mount": {"dependency": "todos"},
                    }],
                },
            })

            todos = project / "resources/todos"
            self.write_json(todos / "index.json", {
                "version": 1,
                "id": "todos",
                "entrypoint": {"interface": "main"},
                "interfaces": [{"id": "main", "file": "ui/main.json"}],
                "queries": [],

                "routing": {"file": "routes.json"},
                "routeExports": [{"id": "todoDetails", "route": "details"}],
            })
            self.write_json(todos / "ui/main.json", {
                "root": "main",
                "elements": {"main": {"type": "Main", "props": {}, "children": []}},
            })
            self.write_json(todos / "routes.json", {
                "version": 1,
                "root": {
                    "id": "root",
                    "interface": "main",
                    "children": [{
                        "id": "details",
                        "path": ":todoId",
                        "interface": "main",
                    }],
                },
            })

            report = validate_project(project)
            messages = "\n".join(item.message for item in report.diagnostics)
            self.assertIn("dependencies", messages)
            self.assertIn("routeExports", messages)
            self.assertIn("mount", messages)

    def test_rejects_legacy_cross_resource_declarations(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["dependencies"] = [{"alias": "other", "resource": "other"}]
            index["routeExports"] = [{"id": "home", "route": "root"}]
            index["routing"] = {"file": "routes.json"}
            self.write_json(resource / "index.json", index)
            self.write_json(resource / "routes.json", {
                "version": 1,
                "root": {
                    "id": "root",
                    "children": [{
                        "id": "otherMount",
                        "mount": {"dependency": "other"},
                    }],
                },
            })

            report = validate_project(project)

            messages = "\n".join(item.message for item in report.diagnostics)
            self.assertIn("dependencies", messages)
            self.assertIn("routeExports", messages)
            self.assertIn("mount", messages)

    def test_rejects_legacy_dependency_navigation_action(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            ui = project / "resources/main/ui/main.json"
            value = json.loads(ui.read_text())
            value["elements"]["main"]["children"] = ["legacy"]
            value["elements"]["legacy"] = {
                "type": "NavigationItem",
                "props": {
                    "label": "Legacy",
                    "action": {
                        "type": "navigate",
                        "to": {"dependency": "todos", "route": "home"},
                    },
                },
                "children": [],
            }
            self.write_json(ui, value)

            report = validate_project(project)

            self.assertTrue(
                any("dependency" in item.message for item in report.diagnostics),
                report.diagnostics,
            )

    def test_rejects_obsolete_visualization_registry(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            path = project / "resources/main/index.json"
            index = json.loads(path.read_text())
            index["visualizations"] = []
            self.write_json(path, index)

            report = validate_project(project)

            self.assertTrue(any("field: visualizations" in d.message for d in report.diagnostics),
                            report.diagnostics)

    def test_accepts_task_tracker_component(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["queries"] = [{"id": "tasks", "file": "graphql/tasks.graphql"}]
            self.write_json(resource / "index.json", index)
            query = resource / "graphql/tasks.graphql"
            query.parent.mkdir(parents=True, exist_ok=True)
            query.write_text("query Tasks { tasks { uuid } }")
            self.write_json(resource / "ui/main.json", {"root": "tracker", "elements": {
                "tracker": {"type": "TaskTracker", "props": {
                    "data": {
                        "source": "graphql", "queryId": "tasks", "endpoint": "/graphql",
                        "resultPath": ["data", "tasks"],
                    },
                    "spec": {"$file": "../visualizations/tracker.task-tracker.json"},
                }, "children": []},
            }})
            self.write_json(resource / "visualizations/tracker.task-tracker.json", {
                "rowHeight": 42,
            })

            report = validate_project(project)

            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_accepts_vega_with_a_graphql_source_dataset(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["queries"] = [{"id": "tasks", "file": "graphql/tasks.graphql"}]
            self.write_json(resource / "index.json", index)
            query = resource / "graphql/tasks.graphql"
            query.parent.mkdir(parents=True, exist_ok=True)
            query.write_text("query Tasks { tasks { uuid } }")
            self.write_json(resource / "ui/main.json", {"root": "tracker", "elements": {
                "tracker": {"type": "Vega", "props": {
                    "data": {
                        "source": "graphql", "queryId": "tasks", "endpoint": "/graphql",
                        "resultPath": ["data", "tasks"],
                    },
                    "spec": {"$file": "../visualizations/tracker.vega.json"},
                }, "children": []},
            }})
            self.write_json(resource / "visualizations/tracker.vega.json", {
                "data": [{"name": "source"}, {"name": "derived", "source": "source"}],
            })

            report = validate_project(project)

            self.assertEqual(report.errors, 0, report.diagnostics)

            self.write_json(resource / "visualizations/tracker.vega.json", {
                "data": [{"name": "source", "url": "unbound.json"}],
            })
            report = validate_project(project)
            self.assertEqual(report.errors, 1, report.diagnostics)

    def test_accepts_a_nested_resource_route_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["interfaces"].extend([
                {"id": "layout", "file": "ui/layout.json"},
                {"id": "details", "file": "ui/details.json"},
            ])
            index["routing"] = {"file": "routes.json"}
            self.write_json(resource / "index.json", index)
            self.write_json(resource / "ui/layout.json", {"root": "layout", "elements": {
                "layout": {"type": "Main", "props": {}, "children": []},
            }})
            self.write_json(resource / "ui/details.json", {"root": "details", "elements": {
                "details": {"type": "Main", "props": {}, "children": []},
            }})
            self.write_json(resource / "routes.json", {
                "version": 1,
                "root": {
                    "id": "root",
                    "interface": "layout",
                    "children": [
                        {"id": "index", "index": True, "interface": "main"},
                        {"id": "details", "path": ":todoId", "interface": "details"},
                    ],
                },
            })

            report = validate_project(project)

            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_accepts_typed_route_search_parameters(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["routing"] = {"file": "routes.json"}
            self.write_json(resource / "index.json", index)
            self.write_json(resource / "routes.json", {
                "version": 1,
                "root": {
                    "id": "root",
                    "search": {
                        "interval": {
                            "type": "enum", "values": ["1h", "24h"], "default": "24h",
                        },
                        "tag": {
                            "type": "array", "items": {"type": "string", "allowEmpty": False},
                        },
                    },
                },
            })

            report = validate_project(project)

            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_reports_invalid_and_redeclared_route_search_parameters(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["routing"] = {"file": "routes.json"}
            self.write_json(resource / "index.json", index)
            self.write_json(resource / "routes.json", {
                "version": 1,
                "root": {
                    "id": "root",
                    "search": {
                        "interval": {
                            "type": "enum", "values": ["1h"], "default": "24h",
                        },
                        "page": {
                            "type": "array",
                            "items": {"type": "integer"},
                            "default": ["not-an-integer"],
                        },
                    },
                    "children": [{
                        "id": "index", "index": True,
                        "search": {"interval": {"type": "string"}},
                    }],
                },
            })

            report = validate_project(project)

            messages = "\n".join(
                item.message for item in report.diagnostics if item.code == "DP061"
            )
            self.assertIn("default must be one of values", messages)
            self.assertIn("array default contains an invalid item", messages)
            self.assertIn("redeclares search parameter", messages)

    def test_reports_route_tree_semantic_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["routing"] = {"file": "routes.json"}
            self.write_json(resource / "index.json", index)
            self.write_json(resource / "routes.json", {
                "version": 1,
                "root": {
                    "id": "root",
                    "children": [
                        {"id": "page", "index": True, "interface": "missing"},
                        {"id": "page", "index": True, "interface": "main"},
                        {"id": "absolute", "path": "/absolute", "interface": "main"},
                    ],
                },
            })

            report = validate_project(project)

            route_errors = [item for item in report.diagnostics if item.code == "DP061"]
            self.assertGreaterEqual(len(route_errors), 4, report.diagnostics)
            messages = "\n".join(item.message for item in route_errors)
            self.assertIn("unknown interface", messages)
            self.assertIn("Duplicate route id", messages)
            self.assertIn("multiple index routes", messages)
            self.assertIn("relative path", messages)

    def test_reports_unknown_page_filter_option_query(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            self.write_json(resource / "ui/main.json", {
                "root": "filter",
                "elements": {
                    "filter": {
                        "type": "PageFilter",
                        "props": {
                            "control": "select",
                            "parameter": "tag",
                            "label": "Tag",
                            "optionSource": {
                                "source": "graphql",
                                "queryId": "missing",
                                "endpoint": "/graphql",
                                "parameterBindings": {"category": "category"},
                                "resultPath": ["data", "tags"],
                                "valueField": "id",
                                "labelField": "name",
                            },
                        },
                        "children": [],
                    },
                },
            })

            report = validate_project(project)

            messages = "\n".join(
                item.message for item in report.diagnostics if item.code == "DP064"
            )
            self.assertIn("Unknown PageFilter option query: 'missing'", messages)

    def test_accepts_auditable_contract_mapping_declarations(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["contractMappings"] = [{
                "id": "bank_a_transactions",
                "file": "mappings/bank-a-transactions.json",
            }]
            self.write_json(resource / "index.json", index)
            self.write_json(resource / "mappings/bank-a-transactions.json", {
                "id": "bank_a_transactions",
                "version": "1",
                "status": "needs_confirmation",
                "sourceFormat": {"id": "bank_a", "version": "1"},
                "targetContract": {"id": "transactions", "version": "v1"},
                "view": "bank_a_transactions_v1",
                "confidence": 0.7,
                "fields": [{
                    "target": "value",
                    "sources": ["amount"],
                    "expression": "amount",
                    "conversion": "signed amount",
                }],
                "assumptions": [],
                "diagnostics": [{
                    "code": "SIGN_NEEDS_CONFIRMATION",
                    "message": "Confirm whether debit values are already negative",
                }],
            })

            report = validate_project(project)

            self.assertFalse(report.errors, report.diagnostics)


if __name__ == "__main__":
    unittest.main()
