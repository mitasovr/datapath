import json
import tempfile
import unittest
from pathlib import Path
import sys


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from compile_resources import compile_frontend_resource, compile_application, validate_composition


class CompileResourcesTest(unittest.TestCase):
    def test_relationships_stay_in_the_declaring_subgraph(self):
        for kind in ("model", "command"):
            target = {"name": "rates"}
            relationship = {"kind": "Relationship", "definition": {
                "name": "prices", "target": {kind: target},
            }}
            graphs = {"demo": {"name": "demo", "graphql": {"scope": "pricing"},
                               "objects": [relationship]}}
            validate_composition(graphs)
            for name in (None, "demo"):
                target["subgraph"] = name
                validate_composition(graphs)
            target["subgraph"] = "other"
            with self.assertRaisesRegex(ValueError, "demo.*prices.*other"):
                validate_composition(graphs)

    def write_json(self, path: Path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def test_resource_worker_styles_are_optional_and_scoped_to_resource(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            resource = root / "example"
            ui = {"script": "ui/demo.js"}
            index = {"id": "example", "ui": ui}
            (resource / "ui").mkdir(parents=True)
            (resource / "ui/demo.js").write_text("run()")
            (resource / "ui/demo.css").write_text("button { color: red }")

            def compile_props():
                return compile_frontend_resource(resource, index)["ui"]

            self.assertEqual(compile_props(), {"source": "run()"})
            ui["styles"] = "ui/demo.css"
            self.assertEqual(compile_props()["styles"], "button { color: red }")
            (root / "outside.css").write_text("")
            ui["styles"] = "../outside.css"
            with self.assertRaisesRegex(ValueError, "escapes resource directory"):
                compile_props()

    def pin(self, catalog, root, *dependencies):
        manifest = catalog / root / "index.json"
        index = json.loads(manifest.read_text())
        index["dependencies"] = {}
        for name in dependencies:
            source = catalog / name
            version = json.loads((source / "index.json").read_text())["version"]
            index["dependencies"][name] = version
            target = catalog / "store" / name / version
            target.parent.mkdir(parents=True)
            target.symlink_to(source, target_is_directory=True)
        self.write_json(manifest, index)

    def create_resource(self, catalog: Path, resource_id: str):
        resource = catalog / resource_id
        dbt_project = resource / "dbt/dbt_project.yml"
        dbt_project.parent.mkdir(parents=True)
        dbt_project.write_text(f"name: {resource_id}\nversion: '1.0'\nconfig-version: 2\n")
        self.write_json(
            resource / "index.json",
            {
                "manifestVersion": 1, "version": "0.1.0",
                "id": resource_id,
                "schemas": [
                    {"id": f"{resource_id}_event", "file": "schemas/event.json"},
                ],
                "storage": {"driver": "sqlite", "path": f"{resource_id}.sqlite"},
                "dataTypes": [{
                    "type": f"{resource_id}_event",
                    "schema": "schemas/event.json",
                    "table": f"{resource_id}_events",
                }],
                "hasura": "hasura/subgraph.json",
            },
        )
        self.write_json(
            resource / "schemas/event.json",
            {"type": "object", "properties": {"type": {"const": f"{resource_id}_event"}}},
        )
        self.write_json(
            resource / "hasura/subgraph.json",
            {"name": resource_id, "graphql": {"scope": "test"}, "objects": []},
        )

    def create_sqlite_resource(self, catalog: Path, resource_id: str):
        resource = catalog / resource_id
        dbt_project = resource / "dbt/dbt_project.yml"
        dbt_project.parent.mkdir(parents=True)
        dbt_project.write_text(f"name: {resource_id}\nversion: '1.0'\nconfig-version: 2\n")
        self.write_json(
            resource / "index.json",
            {
                "manifestVersion": 1, "version": "0.1.0",
                "id": resource_id,
                "schemas": [
                    {"id": f"{resource_id}_event", "file": "schemas/event.json"},
                ],
                "storage": {"driver": "sqlite", "path": f"{resource_id}.sqlite"},
                "dataTypes": [{
                    "type": f"{resource_id}_event",
                    "schema": "schemas/event.json",
                    "table": f"{resource_id}_events",
                }],
                "hasura": "hasura/subgraph.json",
            },
        )
        self.write_json(
            resource / "schemas/event.json",
            {"type": "object", "properties": {"type": {"const": f"{resource_id}_event"}}},
        )
        self.write_json(
            resource / "hasura/subgraph.json",
            {"name": resource_id, "graphql": {"scope": "test"}, "objects": []},
        )

    def test_compiles_inline_data_type_and_write_check(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            catalog = root / "catalog"
            output = root / "compiled"
            self.create_resource(catalog, "todo")
            manifest = catalog / "todo/index.json"
            index = json.loads(manifest.read_text())
            event = index["dataTypes"][0]
            event["writeCheck"] = "invalid_todos"
            self.write_json(manifest, index)
            compile_application(catalog / "todo", output, "todo", "test")
            registry = json.loads((output / "form-api/data-types.json").read_text())
            entry = registry["todo_event"]
            self.assertEqual(entry["writeCheck"], "invalid_todos")
            self.assertEqual(entry["storage"], {"driver": "sqlite", "path": "todo.sqlite"})

            for key, invalid, error in [
                ("writeCheck", "invalid todos", "writeCheck"),
                ("schema", "../event.json", "escapes resource directory"),
                ("sourceInstance", {"type": "todo_event", "idField": "todo_id",
                                    "snapshotFields": {"label": "label"}}, "invalid inline data type"),
            ]:
                with self.subTest(key=key):
                    index["dataTypes"] = [dict(event, **{key: invalid})]
                    self.write_json(manifest, index)
                    with self.assertRaisesRegex(ValueError, error):
                        compile_application(catalog / "todo", output, "todo", "test")

            index["dataTypes"] = ["data-types/event.json"]
            self.write_json(manifest, index)
            with self.assertRaisesRegex(ValueError, "data type"):
                compile_application(catalog / "todo", output, "todo", "test")

    def test_compiles_event_source_and_dbt_subscription(self):
        with tempfile.TemporaryDirectory() as temporary:
            catalog = Path(temporary) / "catalog"
            output = Path(temporary) / "compiled"
            for name in ("uploader", "budget"):
                self.create_sqlite_resource(catalog, name)
                manifest = catalog / f"{name}/index.json"
                index = json.loads(manifest.read_text())
                if name == "uploader":
                    index["eventSource"] = "ready_events"
                else:
                    index["storage"]["attachments"] = ["uploader"]
                    index["triggers"] = [{"event": "file.ready", "action": "dbt",
                                          "attributes": {"select": "tag:upload+"}}]
                self.write_json(manifest, index)
            self.pin(catalog, "budget", "uploader")
            compile_application(catalog / "budget", output, "budget", "test", catalog / "store")
            registry = json.loads((output / "dbt/events.json").read_text())
            self.assertEqual(registry["uploader"]["eventSource"], "ready_events")
            self.assertEqual(registry["budget"]["attachments"], ["uploader"])
            self.assertEqual(registry["budget"]["triggers"], index["triggers"])
            index["storage"]["attachments"] = ["unknown"]
            self.write_json(manifest, index)
            with self.assertRaisesRegex(ValueError, "direct SQLite dependency"):
                compile_application(catalog / "budget", output, "budget", "test", catalog / "store")

    def test_compiles_sqlite_collections_from_authored_connector_schema(self):
        with tempfile.TemporaryDirectory() as temporary:
            catalog = Path(temporary) / "catalog"
            output = Path(temporary) / "compiled"
            self.create_sqlite_resource(catalog, "banking")
            resource = catalog / "banking"
            index = json.loads((resource / "index.json").read_text())
            del index["dataTypes"]
            self.write_json(resource / "index.json", index)
            ndc_fields = {
                name: {"type": {"type": "array", "element_type": {
                    "type": "named", "name": element,
                }}}
                for name, element in [("tags", "text"), ("matches", "json")]
            }
            self.write_json(resource / "hasura/subgraph.json", {
                "name": "banking", "graphql": {"scope": "test"},
                "objects": [{"kind": "DataConnectorLink", "definition": {
                    "name": "banking_db",
                    "url": {"singleUrl": {
                        "value": "http://sqlite-connector:3000/ndc/banking",
                    }},
                    "schema": {"schema": {
                        "collections": [{"name": "transactions", "type": "transaction_row"}],
                        "object_types": {"transaction_row": {"fields": ndc_fields}},
                    }},
                }}],
            })
            compile_application(catalog / "banking", output, "banking", "test")
            self.assertEqual(json.loads((output / "form-api/sqlite-collections.json").read_text()), {
                "banking": {
                    "resourceId": "banking",
                    "storage": {"driver": "sqlite", "path": "banking.sqlite"},
                    "collections": [{
                        "name": "transactions",
                        "jsonArrayColumns": {"tags": "text", "matches": "json"},
                    }],
                },
            })

    def configure_frontend_resource(self, catalog: Path, resource_id: str):
        resource = catalog / resource_id
        index = json.loads((resource / "index.json").read_text())
        index.update({
            "ui": {"script": "ui/app.js"},
            "queries": [],
        })
        self.write_json(resource / "index.json", index)
        (resource / 'ui/app.js').parent.mkdir(parents=True, exist_ok=True)
        (resource / 'ui/app.js').write_text("run()")

    def test_rejects_legacy_cross_resource_declarations(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            catalog = root / "catalog"
            self.create_sqlite_resource(catalog, "main")
            self.configure_frontend_resource(catalog, "main")
            manifest = json.loads((catalog / "main/index.json").read_text())
            manifest["dependencies"] = [{"alias": "legacy", "resource": "main"}]
            manifest["routeExports"] = [{"id": "home", "route": "root"}]
            self.write_json(catalog / "main/index.json", manifest)

            with self.assertRaisesRegex(ValueError, "dependencies|routeExports"):
                compile_application(catalog / "main", root / "compiled", "main", "test")

    def test_combines_resources_into_one_runtime_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            catalog = root / "catalog"
            output = root / "compiled"
            self.create_resource(catalog, "news")
            self.create_resource(catalog, "trends")

            # Data-only resources can own GraphQL fields under a different subgraph name.
            self.write_json(catalog / "trends/hasura/subgraph.json", {
                "name": "metrics", "graphql": {"scope": "aggregates"}, "objects": [],
            })
            self.pin(catalog, "news", "trends")
            compile_application(catalog / "news", output, "news", "test", catalog / "store")

            subgraphs = json.loads((output / "hasura/subgraphs.json").read_text())
            self.assertEqual([subgraph["name"] for subgraph in subgraphs], ["metrics", "news"])
            frontend = json.loads((output / "frontend/index.json").read_text())
            self.assertEqual(frontend["graphqlResources"], {
                "metrics__aggregates__": {"id": "trends", "scope": "aggregates"},
                "news__test__": {"id": "news", "scope": "test"},
            })
            schemas = json.loads((output / "form-api/schemas.json").read_text())
            self.assertEqual(sorted(schemas), ["news_event", "trends_event"])
            data_types = json.loads((output / "form-api/data-types.json").read_text())
            self.assertEqual(sorted(data_types), ["news_event", "trends_event"])
            self.assertEqual(data_types["news_event"]["storage"]["path"], "news.sqlite")

    def test_scopes_colliding_form_types_to_their_resources(self):
        with tempfile.TemporaryDirectory() as temporary:
            catalog = Path(temporary) / "catalog"
            output = Path(temporary) / "compiled"
            resources = ("alpha", "beta", "gamma")
            for name in resources:
                self.create_resource(catalog, name)
                manifest = catalog / f"{name}/index.json"
                index = json.loads(manifest.read_text())
                index["ui"] = {"script": "app.js"}
                (manifest.parent / 'app.js').parent.mkdir(parents=True, exist_ok=True)
                (manifest.parent / 'app.js').write_text("run()")
                entry = index["dataTypes"][0]
                if name != "gamma":
                    entry["type"] = "shared_event"
                self.write_json(manifest, index)
                self.write_json(manifest.parent / entry["schema"], {
                    "type": "object",
                    "properties": {"type": {"const": entry["type"]}},
                })

            self.pin(catalog, "alpha", "beta", "gamma")
            compile_application(catalog / "alpha", output, "alpha", "test", catalog / "store")

            registry = json.loads((output / "form-api/data-types.json").read_text())
            self.assertEqual(list(registry), ["alpha:shared_event", "beta:shared_event", "gamma_event"])
            for name in resources:
                ui = json.loads((output / f"frontend/resources/{name}.json").read_text())
                self.assertEqual(ui.get("workerFormTypes", []), ["gamma_event"] if name == "gamma" else [])
                type_name = "gamma_event" if name == "gamma" else "shared_event"
                key = type_name if name == "gamma" else f"{name}:{type_name}"
                self.assertEqual(registry[key]["resourceId"], name)
                self.assertEqual(registry[key]["type"], type_name)
                self.assertEqual(registry[key]["table"], f"{name}_events")

            manifest = catalog / "alpha/index.json"
            index = json.loads(manifest.read_text())
            index["dataTypes"].append(dict(index["dataTypes"][0], table="other_events"))
            self.write_json(manifest, index)
            with self.assertRaisesRegex(ValueError, "Duplicate data type: alpha:shared_event"):
                compile_application(catalog / "alpha", output, "alpha", "test", catalog / "store")

    def test_compiles_a_sqlite_only_resource(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            catalog = root / "catalog"
            output = root / "compiled"
            self.create_sqlite_resource(catalog, "tasks")

            compile_application(catalog / "tasks", output, "tasks", "test")
            self.assertEqual({p.name for p in output.iterdir()}, {"dbt", "frontend", "hasura", "form-api", "resources.json"})

            self.assertEqual(
                json.loads((output / "form-api/data-types.json").read_text())["tasks_event"]["storage"]["path"],
                "tasks.sqlite",
            )

    def test_compiles_an_absolute_external_resource_without_leaking_its_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            external_catalog = root / "external"
            output = root / "compiled"
            self.create_sqlite_resource(external_catalog, "external")
            self.configure_frontend_resource(external_catalog, "external")
            external = external_catalog / "external"

            compile_application(external, output, "external", "test")

            index = json.loads((output / "frontend/index.json").read_text())
            self.assertEqual(index["defaultResource"], "external")
            self.assertNotIn(str(external), json.dumps(index))

    def test_only_the_root_has_a_prefix_and_neither_ui_requires_routes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            catalog = root / "catalog"
            output = root / "compiled"
            for name in ("tasks", "reports"):
                self.create_sqlite_resource(catalog, name)
                self.configure_frontend_resource(catalog, name)
            self.pin(catalog, "tasks", "reports")
            compile_application(catalog / "tasks", output, "tasks", "test", catalog / "store")
            for name in ("tasks", "reports"):
                worker = json.loads((output / f"frontend/resources/{name}.json").read_text())
                self.assertEqual(worker["ui"], {"source": "run()"})
                self.assertNotIn("routes", worker)
            entries = json.loads((output / "frontend/index.json").read_text())["resources"]
            self.assertEqual([e["id"] for e in entries if "prefix" in e], ["tasks"])

    def test_rejects_retired_routing_field(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.create_sqlite_resource(root, "tasks")
            self.configure_frontend_resource(root, "tasks")
            manifest = root / "tasks/index.json"
            index = json.loads(manifest.read_text())
            self.write_json(manifest, dict(index, routing={"file": "routes.json"}))
            self.write_json(root / "tasks/routes.json", {"version": 1, "root": {"id": "tasks"}})
            with self.assertRaisesRegex(ValueError, "routing"):
                compile_application(root / "tasks", root / "compiled", "tasks", "test")

    def test_rejects_composed_graphql_name_collisions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            catalog = root / "catalog"
            self.create_resource(catalog, "news")
            subgraph = catalog / "news/hasura/subgraph.json"
            value = json.loads(subgraph.read_text())
            value["objects"] = [
                {
                    "kind": "Model",
                    "definition": {"graphql": {"selectMany": {"queryRootField": "items"}}},
                },
                {
                    "kind": "Model",
                    "definition": {"graphql": {"selectMany": {"queryRootField": "items"}}},
                },
            ]
            self.write_json(subgraph, value)

            with self.assertRaisesRegex(ValueError, "GraphQL root field"):
                compile_application(catalog / "news", root / "compiled", "news", "test")


if __name__ == "__main__":
    unittest.main()
