import json
from pathlib import Path
from shutil import copytree
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))

from validation import Report, validate_application, validate_resource


class ValidationTest(unittest.TestCase):
    def write_json(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def create_resource(self, root):
        resource = root / "main"
        self.write_json(resource / "index.json", {
            "manifestVersion": 1, "version": "0.1.0",
            "id": "main",
            "ui": {"script": "ui/app.js"},
            "queries": [],

        })
        (resource / 'ui/app.js').parent.mkdir(parents=True, exist_ok=True)
        (resource / 'ui/app.js').write_text("run()")
        return resource

    def validate(self, resource):
        return validate_application(resource, resource.parent)[0]

    def test_accepts_minimal_resource(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = self.validate(self.create_resource(Path(temporary)))
            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_validates_inline_data_type_without_a_static_view_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            resource = self.create_resource(Path(temporary))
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
            report = self.validate(resource)
            self.assertEqual(report.errors, 0, report.diagnostics)

            for data_types in [
                ["event.json"],
                [dict(event, writeCheck="invalid identifier")],
                [dict(event, schema="../schema.json")],
                [event, event],
            ]:
                with self.subTest(data_types=data_types):
                    self.write_json(index_path, dict(index, dataTypes=data_types))
                    self.assertGreater(self.validate(resource).errors, 0)

            dbt_project.unlink()
            self.write_json(index_path, index)
            self.assertTrue(any("dbt/dbt_project.yml" in diagnostic.message
                                for diagnostic in self.validate(resource).diagnostics))
            dbt_project.write_text("name: main\nversion: '1.0'\nconfig-version: 2\n")
            self.write_json(index_path, dict(index, storage=dict(storage, views=[])))
            self.assertGreater(self.validate(resource).errors, 0)

    def test_allows_same_form_type_in_distinct_resources(self):
        with tempfile.TemporaryDirectory() as temporary:
            main = self.create_resource(Path(temporary))
            other = main.parent / "other/0.1.0"
            copytree(main, other)
            for name, resource in (("main", main), ("other", other)):
                index_path = resource / "index.json"
                index = json.loads(index_path.read_text())
                index.update({
                    "id": name, "storage": {"driver": "sqlite", "path": f"{name}.sqlite"},
                    "dataTypes": [{"type": "shared_event", "table": "events", "schema": "event.json"}],
                })
                if name == "main":
                    index["dependencies"] = {"other": "0.1.0"}
                self.write_json(index_path, index)
                self.write_json(resource / "event.json", {"type": "object"})
                dbt_project = resource / "dbt/dbt_project.yml"
                dbt_project.parent.mkdir()
                dbt_project.write_text(f"name: {name}\nversion: '1.0'\nconfig-version: 2\n")

            report = self.validate(main)
            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_tracker_owns_its_worker(self):
        main_resource = CLI.parents[1] / "examples/basic/tasktracker"
        main_index = json.loads((main_resource / "index.json").read_text())
        self.assertNotIn("routing", main_index)
        self.assertFalse((main_resource / "routes.json").exists())
        tracker = main_index["ui"]
        self.assertEqual(set(tracker), {"script", "styles"})
        runtime_source = (
            CLI.parents[1] / "runtime/frontend/packages/ui-runtime/src/index.tsx"
        ).read_text()
        self.assertNotIn("Available resources", runtime_source)

    def test_hacker_news_home_is_a_single_worker_without_navigation(self):
        home = CLI.parents[1] / "examples/basic/hacker_news"
        self.assertEqual(json.loads((home / "index.json").read_text())["id"], "hacker_news")
        self.assertEqual(json.loads((home / "hasura/subgraph.json").read_text())["name"], "hacker_news")
        self.assertIn("name: hacker_news", (home / "dbt/dbt_project.yml").read_text())
        interface = json.loads((home / "index.json").read_text())["ui"]
        source = (home / interface["script"]).read_text()
        declaration = json.loads((home / "index.json").read_text())
        self.assertEqual([q["id"] for q in declaration["queries"]], ["front_page"])
        for value in ("Hacker News", "Stories by day", "FrontPage", "hacker_news__hackernews__front_page"):
            self.assertIn(value, source)
        self.assertNotIn("Available resources", source)
        self.assertEqual([item["type"] for item in declaration["dataTypes"]], ["story_read_event"])
        self.assertIn("story_read_event", source)
        self.assertIn("is_read", source)
        self.assertTrue({"eventSource","connectors","connections"}.isdisjoint(declaration))
        self.assertIn('label: "Hacker News", prefix: "hacker-news"', (CLI.parents[1] / "examples/basic/main/ui/app.jsx").read_text())

    def test_journal_contract(self):
        from contracts.connections import duckdb_storage
        root = CLI.parents[1] / "examples/basic/hacker_news"
        index = json.loads((root / "index.json").read_text())
        self.assertTrue(duckdb_storage(index))
        for change in ({"path": "../bad.duckdb"}, {"sql":"../other.sql"}, {"flag":"id"}, {"path":"bad.db"}):
            with self.assertRaises(ValueError):
                duckdb_storage({**index, "storage": {**index["storage"], **change}})
        for change in ({"dataTypes":[]}, {"connections":{}}, {"hasura":None},
                       {"dataTypes":[{**index["dataTypes"][0],"writeCheck":"checks"}]}):
            with self.assertRaises(ValueError):
                duckdb_storage({**index, **change})

    def test_duckdb_journal_requires_dbt_and_rejects_sql(self):
        from contracts.connections import duckdb_storage
        source = CLI.parents[1] / "examples/basic/hacker_news"
        index = json.loads((source / "index.json").read_text())
        self.assertNotIn("sql", index["storage"])
        with self.assertRaises(ValueError):
            duckdb_storage({**index, "storage": {**index["storage"], "sql":"duckdb.sql"}})
        with tempfile.TemporaryDirectory() as work:
            resource = self.create_resource(Path(work))
            copytree(source, resource, dirs_exist_ok=True)
            self.write_json(resource / "index.json", {**index, "id":"main"})
            (resource / "dbt/dbt_project.yml").unlink()
            self.assertIn("dbt/dbt_project.yml", str(self.validate(resource).diagnostics))

    def test_managed_duckdb_without_rest(self):
        import io
        import zipfile
        from resource_package import pack
        sys.path.insert(0, str(CLI.parent / "data/scripts"))
        from compile_resources import compile_application
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            resource = self.create_resource(root)
            source = CLI.parents[1] / "examples/basic/hacker_news"
            copytree(source, resource, dirs_exist_ok=True)
            index = json.loads((resource / "index.json").read_text())
            index["id"] = "main"
            index["storage"].pop("restMounts")
            index.pop("restConnectors")
            index.pop("restConnections")
            (resource / "rest/algolia.json").unlink()
            (resource / "dbt/models/live_stories.sql").write_text("select 1 as id")
            subgraph = resource / "hasura/subgraph.json"
            subgraph.write_text(subgraph.read_text().replace("hacker_news", "main"))
            self.write_json(resource / "index.json", index)
            report = self.validate(resource)
            self.assertEqual(report.errors, 0, report.diagnostics)
            with zipfile.ZipFile(io.BytesIO(pack(resource)[1])) as package:
                self.assertIn("dbt/models/read_events.sql", package.namelist())
                self.assertNotIn("rest.yaml", package.namelist())
            output = root / "compiled"
            compile_application(resource, output, "main", "test")
            self.assertTrue(json.loads((output / "duckdb/main.json").read_text())["managed"])
            self.assertTrue((output / "duckdb-dbt/main/dbt/dbt_project.yml").is_file())
            self.assertFalse((output / "duckdb/main.yaml").exists())
            self.assertFalse((output / "dbt/main").exists())
            index.pop("hasura")
            index["queries"] = []
            self.write_json(resource / "index.json", index)
            self.assertEqual(self.validate(resource).errors, 0)
            compile_application(resource, output, "main", "test")
            self.assertNotIn("schema", json.loads((output / "duckdb/main.json").read_text()))
            self.assertIn("story_read_event", json.loads((output / "form-api/data-types.json").read_text()))
            (resource / "dbt/dbt_project.yml").unlink()
            self.assertTrue(self.validate(resource).errors)
            with self.assertRaises(ValueError):
                compile_application(resource, output, "main", "test")

    def test_duckdb_driver_for_reads_only(self):
        with tempfile.TemporaryDirectory() as work:
            resource = self.create_resource(Path(work))
            manifest = resource / "index.json"
            index = json.loads(manifest.read_text())
            self.write_json(manifest, {**index, "storage": {"driver":"duckdb", "manifest":"rest.yaml"}})
            self.assertTrue(self.validate(resource).errors)
            (resource / "rest.yaml").write_text("tables: {}")
            self.assertTrue(self.validate(resource).errors)
            self.write_json(manifest, {**index, "storage": {"driver":"duckdb", "manifest":"../rest.yaml"}})
            self.assertTrue(self.validate(resource).errors)
            storage = {"driver": "duckdb", "path": "catalog.duckdb"}
            self.write_json(manifest, {**index, "storage": storage})
            self.assertEqual(self.validate(resource).errors, 0)
            for extra in ({"eventSource":"jobs"}, {"connections":{}}, {"dataTypes":[]},
                          {"storage":{**storage, "manifest":"rest.yaml"}},
                          {"storage":{**storage, "path":"../other.duckdb"}}):
                self.write_json(manifest, {**index, "storage": storage, **extra})
                self.assertTrue(self.validate(resource).errors, extra)

    def test_setup_backend_does_not_receive_browser_credentials(self):
        nginx = (CLI.parents[1] / "runtime/frontend/apps/web/nginx.conf").read_text()
        setup = nginx.split("location = ${DATAPATH_BASE_PATH}/api/rest-connections {", 1)[1].split("}", 1)[0]
        self.assertIn("proxy_set_header Host $http_host;", setup)
        for header in ("Authorization", "Cookie", "Proxy-Authorization"):
            self.assertIn(f'proxy_set_header {header} "";', setup)

    def test_gateway_keeps_mount_redirects_on_the_public_origin(self):
        nginx = (
            CLI.parents[1] / "runtime/frontend/apps/web/nginx.conf"
        ).read_text()

        self.assertIn("absolute_redirect off;", nginx)

    def test_reports_broken_ui_reference_with_stable_code(self):
        with tempfile.TemporaryDirectory() as temporary:
            resource = self.create_resource(Path(temporary))
            ui = resource / "index.json"
            value = json.loads(ui.read_text())
            value["ui"]["script"] = "missing.js"
            ui.write_text(json.dumps(value))

            report = self.validate(resource)

            self.assertIn("DP020", [item.code for item in report.diagnostics])

    def test_rejects_legacy_cross_resource_declarations(self):
        with tempfile.TemporaryDirectory() as temporary:
            resource = self.create_resource(Path(temporary))
            index = json.loads((resource / "index.json").read_text())
            index["dependencies"] = [{"alias": "other", "resource": "other"}]
            index["routeExports"] = [{"id": "home", "route": "root"}]
            self.write_json(resource / "index.json", index)

            report = Report(resource)
            validate_resource(resource, report)

            messages = "\n".join(item.message for item in report.diagnostics)
            self.assertIn("dependencies", messages)
            self.assertIn("routeExports", messages)

    def test_rejects_obsolete_visualization_registry(self):
        with tempfile.TemporaryDirectory() as temporary:
            resource = self.create_resource(Path(temporary))
            path = resource / "index.json"
            index = json.loads(path.read_text())
            index["visualizations"] = []
            self.write_json(path, index)

            report = self.validate(resource)

            self.assertTrue(any("field: visualizations" in d.message for d in report.diagnostics),
                            report.diagnostics)

    def test_rejects_routing_even_with_a_valid_route_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            resource = self.create_resource(Path(temporary))
            manifest = resource / "index.json"
            index = json.loads(manifest.read_text())
            self.write_json(manifest, dict(index, routing={"file": "routes.json"}))
            self.write_json(resource / "routes.json", {"version": 1, "root": {"id": "home"}})
            report = self.validate(resource)
            self.assertTrue(any("routing" in item.message for item in report.diagnostics))
            self.assertNotIn(resource / "routes.json", report.checked_files)
