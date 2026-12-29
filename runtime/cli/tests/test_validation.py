import json
from pathlib import Path
from shutil import copytree
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))

from validation import validate_project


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
            "manifestVersion": 1, "version": "0.1.0",
            "id": "main",
            "ui": {"script": "ui/app.js"},
            "queries": [],

        })
        (resource / 'ui/app.js').parent.mkdir(parents=True, exist_ok=True)
        (resource / 'ui/app.js').write_text("run()")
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
            (linked / "ui/app.js").rename(linked.parent / "outside.json")
            index["ui"]["script"] = "../outside.json"
            self.write_json(index_path, index)
            report = validate_project(project)
            self.assertIn("DP020", {item.code for item in report.diagnostics})

    def test_requires_an_object_even_for_non_default_resource_manifests(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            manifest = json.loads((project / "project.json").read_text())
            manifest["resources"].append({"path": "resources/extra", "prefix": "extra"})
            self.write_json(project / "project.json", manifest)
            for value in (None, [], True):
                with self.subTest(value=value):
                    self.write_json(project / "resources/extra/index.json", value)
                    report = validate_project(project)
                    self.assertEqual([item.code for item in report.diagnostics], ["DP010"])

    def test_reports_all_missing_dependencies_and_rejects_cycles_outside_the_default(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            manifest = json.loads((project / "project.json").read_text())
            main = json.loads((project / "resources/main/index.json").read_text())
            for name in ("left", "right"):
                folder = project / "resources" / name
                copytree(project / "resources/main", folder)
                self.write_json(folder / "index.json", {
                    **main, "id": name, "dependencies": {"other_" + name: "2.0.0"},
                })
                manifest["resources"].append({"path": "resources/" + name, "prefix": name})
            self.write_json(project / "project.json", manifest)
            messages = " ".join(d.message for d in validate_project(project).diagnostics)
            self.assertIn("left -> other_left 2.0.0", messages)
            self.assertIn("right -> other_right 2.0.0", messages)
            for name, peer in (("left", "right"), ("right", "left")):
                self.write_json(project / "resources" / name / "index.json", {
                    **main, "id": name, "dependencies": {peer: main["version"]},
                })
            self.assertIn("Dependency cycle", validate_project(project).diagnostics[0].message)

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

    def test_allows_same_form_type_in_distinct_resources(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            manifest_path = project / "project.json"
            manifest = json.loads(manifest_path.read_text())
            manifest["resources"].append({"path": "resources/other", "prefix": "other"})
            self.write_json(manifest_path, manifest)
            copytree(project / "resources/main", project / "resources/other")
            for name in ("main", "other"):
                resource = project / "resources" / name
                index_path = resource / "index.json"
                index = json.loads(index_path.read_text())
                index.update({
                    "id": name, "storage": {"driver": "sqlite", "path": f"{name}.sqlite"},
                    "dataTypes": [{"type": "shared_event", "table": "events", "schema": "event.json"}],
                })
                self.write_json(index_path, index)
                self.write_json(resource / "event.json", {"type": "object"})
                dbt_project = resource / "dbt/dbt_project.yml"
                dbt_project.parent.mkdir()
                dbt_project.write_text(f"name: {name}\nversion: '1.0'\nconfig-version: 2\n")

            report = validate_project(project)
            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_repository_project_is_ready_for_single_project_routing(self):
        project = CLI.parents[1] / "examples/basic/.datapath"
        manifest = json.loads((project / "project.json").read_text())

        self.assertEqual(manifest["defaultResource"], "main")
        self.assertEqual(
            {
                Path(entry["path"]).name: entry["prefix"]
                for entry in manifest["resources"]
            },
            {"main": "main", "tasktracker": "tasktracker", "codex": "codex", "uploader": "uploader",
             "hacker_news": "hacker-news", "personal_budget": "personal-budget", "table_browser": "tables",
             "react_demo": "react-demo", "tic_tac_toe": "tic-tac-toe", "todolist": "todolist"},
        )
        main_resource = project / "resources/tasktracker"
        main_index = json.loads((main_resource / "index.json").read_text())
        self.assertEqual(main_index["routing"], {"file": "routes.json"})
        routes = json.loads((main_resource / "routes.json").read_text())
        self.assertEqual(set(routes["root"]["search"]), {"interval", "status", "task", "detail"})
        tracker = main_index["ui"]
        self.assertEqual(set(tracker), {"script", "styles"})
        runtime_source = (
            CLI.parents[1] / "runtime/frontend/packages/ui-runtime/src/index.tsx"
        ).read_text()
        self.assertNotIn("Available resources", runtime_source)

        report = validate_project(project)
        self.assertEqual(report.errors, 0, report.diagnostics)

    def test_hacker_news_home_is_a_single_worker_without_navigation(self):
        project = CLI.parents[1] / "examples/basic/.datapath"
        entries = json.loads((project / "project.json").read_text())["resources"]
        home = project / next(entry["path"] for entry in entries if entry["prefix"] == "hacker-news")
        self.assertEqual(home.name, "hacker_news")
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
        self.assertIn('label: "Hacker News", prefix: "hacker-news"', (CLI.parents[1] / "examples/basic/.datapath/resources/main/ui/app.jsx").read_text())

    def test_journal_contract(self):
        from contracts.connections import duckdb_storage
        root = CLI.parents[1] / "examples/basic/.datapath/resources/hacker_news"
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
        source = CLI.parents[1] / "examples/basic/.datapath/resources/hacker_news"
        index = json.loads((source / "index.json").read_text())
        self.assertNotIn("sql", index["storage"])
        with self.assertRaises(ValueError):
            duckdb_storage({**index, "storage": {**index["storage"], "sql":"duckdb.sql"}})
        with tempfile.TemporaryDirectory() as work:
            project = self.create_project(Path(work))
            root = project / "resources/main"
            copytree(source, root, dirs_exist_ok=True)
            self.write_json(root / "index.json", {**index, "id":"main"})
            (root / "dbt/dbt_project.yml").unlink()
            self.assertIn("dbt/dbt_project.yml", str(validate_project(project).diagnostics))

    def test_managed_duckdb_without_rest(self):
        import io
        import zipfile
        from resource_package import pack
        sys.path.insert(0, str(CLI.parent / "data/scripts"))
        from compile_resources import compile_project
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            project = self.create_project(root)
            directory = project / "resources/main"
            source = CLI.parents[1] / "examples/basic/.datapath/resources/hacker_news"
            copytree(source, directory, dirs_exist_ok=True)
            index = json.loads((directory / "index.json").read_text())
            index["id"] = "main"
            index["storage"].pop("restMounts")
            index.pop("restConnectors")
            index.pop("restConnections")
            (directory / "rest/algolia.json").unlink()
            (directory / "dbt/models/live_stories.sql").write_text("select 1 as id")
            subgraph = directory / "hasura/subgraph.json"
            subgraph.write_text(subgraph.read_text().replace("hacker_news", "main"))
            self.write_json(directory / "index.json", index)
            report = validate_project(project)
            self.assertEqual(report.errors, 0, report.diagnostics)
            with zipfile.ZipFile(io.BytesIO(pack(directory)[1])) as package:
                self.assertIn("dbt/models/read_events.sql", package.namelist())
                self.assertNotIn("rest.yaml", package.namelist())
            output = root / "compiled"
            compile_project(project, output)
            self.assertTrue(json.loads((output / "duckdb/main.json").read_text())["managed"])
            self.assertTrue((output / "duckdb-dbt/main/dbt/dbt_project.yml").is_file())
            self.assertFalse((output / "duckdb/main.yaml").exists())
            self.assertFalse((output / "dbt/main").exists())
            index.pop("hasura")
            index["queries"] = []
            self.write_json(directory / "index.json", index)
            self.assertEqual(validate_project(project).errors, 0)
            compile_project(project, output)
            self.assertNotIn("schema", json.loads((output / "duckdb/main.json").read_text()))
            self.assertIn("story_read_event", json.loads((output / "form-api/data-types.json").read_text()))
            (directory / "dbt/dbt_project.yml").unlink()
            self.assertTrue(validate_project(project).errors)
            with self.assertRaises(ValueError):
                compile_project(project, output)

    def test_duckdb_driver_for_reads_only(self):
        with tempfile.TemporaryDirectory() as work:
            project = self.create_project(Path(work))
            directory = project / "resources/main"
            manifest = directory / "index.json"
            index = json.loads(manifest.read_text())
            self.write_json(manifest, {**index, "storage": {"driver":"duckdb", "manifest":"rest.yaml"}})
            self.assertTrue(validate_project(project).errors)
            (directory / "rest.yaml").write_text("tables: {}")
            self.assertTrue(validate_project(project).errors)
            self.write_json(manifest, {**index, "storage": {"driver":"duckdb", "manifest":"../rest.yaml"}})
            self.assertTrue(validate_project(project).errors)
            storage = {"driver": "duckdb", "path": "catalog.duckdb"}
            self.write_json(manifest, {**index, "storage": storage})
            self.assertEqual(validate_project(project).errors, 0)
            for extra in ({"eventSource":"jobs"}, {"connections":{}}, {"dataTypes":[]},
                          {"storage":{**storage, "manifest":"rest.yaml"}},
                          {"storage":{**storage, "path":"../other.duckdb"}}):
                self.write_json(manifest, {**index, "storage": storage, **extra})
                self.assertTrue(validate_project(project).errors, extra)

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
                "manifestVersion": 1, "version": "0.1.0",
                "id": "other",
                "ui": {"script": "ui/app.js"},
                "queries": [],

            })
            (other / 'ui/app.js').parent.mkdir(parents=True, exist_ok=True)
            (other / 'ui/app.js').write_text("run()")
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
                    "manifestVersion": 1, "version": "0.1.0",
                    "id": "other",
                    "ui": {"script": "ui/app.js"},
                    "queries": [],

                })
                (other / 'ui/app.js').parent.mkdir(parents=True, exist_ok=True)
                (other / 'ui/app.js').write_text("run()")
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
                "manifestVersion": 1, "version": "0.1.0",
                "id": "external",
                "ui": {"script": "ui/app.js"},
                "queries": [],

            })
            (external / 'ui/app.js').parent.mkdir(parents=True, exist_ok=True)
            (external / 'ui/app.js').write_text("run()")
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
            ui = project / "resources/main/index.json"
            value = json.loads(ui.read_text())
            value["ui"]["script"] = "missing.js"
            ui.write_text(json.dumps(value))

            report = validate_project(project)

            self.assertIn("DP020", [item.code for item in report.diagnostics])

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
                    "children": [{
                        "id": "todosMount",
                        "path": "todos",
                        "mount": {"dependency": "todos"},
                    }],
                },
            })

            todos = project / "resources/todos"
            self.write_json(todos / "index.json", {
                "manifestVersion": 1, "version": "0.1.0",
                "id": "todos",
                "ui": {"script": "ui/app.js"},
                "queries": [],

                "routing": {"file": "routes.json"},
                "routeExports": [{"id": "todoDetails", "route": "details"}],
            })
            (todos / 'ui/app.js').parent.mkdir(parents=True, exist_ok=True)
            (todos / 'ui/app.js').write_text("run()")
            self.write_json(todos / "routes.json", {
                "version": 1,
                "root": {
                    "id": "root",
                    "children": [{
                        "id": "details",
                        "path": ":todoId",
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

    def test_accepts_a_nested_resource_route_tree(self):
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
                        {"id": "index", "index": True},
                        {"id": "details", "path": ":todoId"},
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
                        {"id": "page", "index": True},
                        {"id": "absolute", "path": "/absolute"},
                    ],
                },
            })

            report = validate_project(project)

            route_errors = [item for item in report.diagnostics if item.code == "DP061"]
            self.assertGreaterEqual(len(route_errors), 4, report.diagnostics)
            messages = "\n".join(item.message for item in route_errors)
            self.assertIn("interface", messages)
            self.assertIn("Duplicate route id", messages)
            self.assertIn("multiple index routes", messages)
            self.assertIn("relative path", messages)
