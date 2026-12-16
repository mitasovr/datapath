import json
import tempfile
import unittest
from pathlib import Path
import sys


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from compile_resources import compile_frontend_resource, compile_project, validate_composition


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
            index = {"id": "example", "entrypoint": {"interface": "demo"},
                     "interfaces": [{"id": "demo", "file": "ui/demo.json"}]}
            props = {"script": {"$file": "demo.js"}}
            ui = {"root": "app", "elements": {
                "app": {"type": "ResourceWorker", "props": props, "children": []},
            }}
            path = resource / "ui/demo.json"
            self.write_json(path, ui)
            path.with_suffix(".js").write_text("run()")
            path.with_suffix(".css").write_text("button { color: red }")

            def compile_props():
                self.write_json(path, ui)
                return compile_frontend_resource(resource, index)["interface"]["elements"]["app"]["props"]

            self.assertEqual(compile_props(), {"source": "run()"})
            props["styles"] = {"$file": "demo.css"}
            self.assertEqual(compile_props()["styles"], "button { color: red }")
            (root / "outside.css").write_text("")
            props["styles"]["$file"] = "../../outside.css"
            with self.assertRaisesRegex(ValueError, "escapes resource directory"):
                compile_props()

    def test_compiles_chart_spec_relative_to_ui_and_rejects_escape(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            resource = root / "banking"
            self.write_json(resource / "charts/ridge.json", {"data": [{"name": "source"}]})
            self.write_json(root / "outside.json", {})
            props = {
                "spec": {"$file": "../charts/ridge.json"},
                "data": {"source": "graphql", "queryId": "daily", "endpoint": "/graphql",
                         "resultPath": ["data", "daily"]},
            }
            index = {
                "id": "banking",
                "entrypoint": {"interface": "analytics"},
                "interfaces": [{"id": "analytics", "file": "ui/analytics.json"}],
                "queries": [{"id": "daily", "file": "daily.graphql"}],
            }
            ui = {"root": "chart", "elements": {
                "chart": {"type": "Vega", "props": props, "children": []},
            }}
            (resource / "daily.graphql").write_text("query Daily { daily { amount } }")
            self.write_json(resource / "ui/analytics.json", ui)
            compiled = compile_frontend_resource(resource, index)
            self.assertEqual(compiled["interface"]["elements"]["chart"]["props"]["spec"],
                             {"data": [{"name": "source"}]})
            props["spec"]["$file"] = "../../outside.json"
            self.write_json(resource / "ui/analytics.json", ui)
            with self.assertRaisesRegex(ValueError, "escapes resource directory"):
                compile_frontend_resource(resource, index)

    def create_resource(self, project: Path, resource_id: str, connection_name: str):
        resource = project / "resources" / resource_id
        dbt_project = resource / "dbt/dbt_project.yml"
        dbt_project.parent.mkdir(parents=True)
        dbt_project.write_text(f"name: {resource_id}\nversion: '1.0'\nconfig-version: 2\n")
        self.write_json(
            resource / "index.json",
            {
                "version": 1,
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
                "steampipe": "steampipe/plugin.json",
                "sql": ["sql/view.sql"],
                "hasura": "hasura/subgraph.json",
            },
        )
        self.write_json(
            resource / "schemas/event.json",
            {"type": "object", "properties": {"type": {"const": f"{resource_id}_event"}}},
        )
        self.write_json(
            resource / "steampipe/plugin.json",
            {
                "version": 1,
                "plugins": [
                    {
                        "id": "hackernews",
                        "source": "turbot/hackernews",
                        "version": "1.2.0",
                        "connections": [
                            {"name": connection_name, "config": {}}
                        ],
                    }
                ],
            },
        )
        sql = resource / "sql/view.sql"
        sql.parent.mkdir(parents=True, exist_ok=True)
        sql.write_text(f"create or replace view public.{resource_id}_view as select 1 as id;\n")
        self.write_json(
            resource / "hasura/subgraph.json",
            {"name": resource_id, "graphql": {"scope": "test"}, "objects": []},
        )

    def create_sqlite_resource(self, project: Path, resource_id: str):
        resource = project / "resources" / resource_id
        dbt_project = resource / "dbt/dbt_project.yml"
        dbt_project.parent.mkdir(parents=True)
        dbt_project.write_text(f"name: {resource_id}\nversion: '1.0'\nconfig-version: 2\n")
        self.write_json(
            resource / "index.json",
            {
                "version": 1,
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
            project = root / ".datapath"
            output = root / "compiled"
            self.write_json(project / "project.json", {
                "version": 1, "id": "test-project", "defaultResource": "todo",
                "resources": [{"path": "resources/todo", "prefix": "todo"}],
            })
            self.create_resource(project, "todo", "test_connection")
            manifest = project / "resources/todo/index.json"
            index = json.loads(manifest.read_text())
            event = index["dataTypes"][0]
            event["writeCheck"] = "invalid_todos"
            self.write_json(manifest, index)
            compile_project(project, output)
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
                        compile_project(project, output)

            index["dataTypes"] = ["data-types/event.json"]
            self.write_json(manifest, index)
            with self.assertRaisesRegex(ValueError, "data type"):
                compile_project(project, output)

    def test_compiles_event_source_and_dbt_subscription(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / ".datapath"
            output = Path(temporary) / "compiled"
            self.write_json(project / "project.json", {
                "version": 1, "id": "test", "defaultResource": "uploader",
                "resources": [{"path": f"resources/{name}", "prefix": name}
                              for name in ("uploader", "budget")],
            })
            for name in ("uploader", "budget"):
                self.create_sqlite_resource(project, name)
                manifest = project / f"resources/{name}/index.json"
                index = json.loads(manifest.read_text())
                if name == "uploader":
                    index["eventSource"] = "ready_events"
                else:
                    index["storage"]["attachments"] = ["uploader"]
                    index["triggers"] = [{"event": "file.ready", "action": "dbt",
                                          "attributes": {"select": "tag:upload+"}}]
                self.write_json(manifest, index)
            compile_project(project, output)
            registry = json.loads((output / "dbt/events.json").read_text())
            self.assertEqual(registry["uploader"]["eventSource"], "ready_events")
            self.assertEqual(registry["budget"]["attachments"], ["uploader"])
            self.assertEqual(registry["budget"]["triggers"], index["triggers"])
            index["storage"]["attachments"] = ["unknown"]
            self.write_json(manifest, index)
            with self.assertRaisesRegex(ValueError, "unknown SQLite resource"):
                compile_project(project, output)

    def test_compiles_sqlite_collections_from_authored_connector_schema(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / ".datapath"
            output = Path(temporary) / "compiled"
            self.write_json(project / "project.json", {
                "version": 1, "id": "test-project", "defaultResource": "banking",
                "resources": [{"path": "resources/banking", "prefix": "banking"}],
            })
            self.create_sqlite_resource(project, "banking")
            resource = project / "resources/banking"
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
            compile_project(project, output)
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

    def configure_frontend_resource(
        self,
        project: Path,
        resource_id: str,
        routes,
        *,
        dependencies=None,
        route_exports=None,
    ):
        resource = project / "resources" / resource_id
        index = json.loads((resource / "index.json").read_text())
        index.update({
            "entrypoint": {"interface": "main"},
            "interfaces": [{"id": "main", "file": "ui/main.json"}],
            "queries": [],

            "routing": {"file": "routes.json"},
        })
        if dependencies is not None:
            index["dependencies"] = dependencies
        if route_exports is not None:
            index["routeExports"] = route_exports
        self.write_json(resource / "index.json", index)
        self.write_json(resource / "ui/main.json", {
            "root": "main",
            "elements": {"main": {"type": "Main", "props": {}, "children": []}},
        })
        self.write_json(resource / "routes.json", routes)

    def test_compiles_route_exports_dependencies_and_mounts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / ".datapath"
            output = root / "compiled"
            self.create_sqlite_resource(project, "shell")
            self.create_sqlite_resource(project, "todos")
            self.configure_frontend_resource(project, "todos", {
                "version": 1,
                "root": {
                    "id": "root",
                    "interface": "main",
                    "children": [
                        {"id": "details", "path": ":todoId", "interface": "main"},
                    ],
                },
            }, route_exports=[{"id": "todoDetails", "route": "details"}])
            self.configure_frontend_resource(project, "shell", {
                "version": 1,
                "root": {
                    "id": "root",
                    "interface": "main",
                    "children": [{
                        "id": "todosMount",
                        "path": "workspaces/:workspaceId/todos",
                        "mount": {"dependency": "todos"},
                    }],
                },
            }, dependencies=[{"alias": "todos", "resource": "todos"}])
            self.write_json(project / "resources/shell/ui/main.json", {
                "root": "navigation",
                "elements": {
                    "navigation": {
                        "type": "NavigationItem",
                        "props": {
                            "label": "Todo",
                            "action": {
                                "type": "navigate",
                                "to": {
                                    "dependency": "todos",
                                    "route": "todoDetails",
                                    "params": {"todoId": "one", "workspaceId": "main"},
                                },
                            },
                        },
                        "children": [],
                    },
                },
            })
            self.write_json(project / "project.json", {
                "version": 1,
                "id": "composition",
                "defaultResource": "shell",
                "resources": [
                    {"path": "resources/shell", "prefix": "shell"},
                    {"path": "resources/todos", "prefix": "todos"},
                ],
            })

            with self.assertRaisesRegex(ValueError, "unsupported fields"):
                compile_project(project, output)

    def test_rejects_legacy_cross_resource_declarations(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / ".datapath"
            self.create_sqlite_resource(project, "main")
            self.configure_frontend_resource(project, "main", {
                "version": 1,
                "root": {
                    "id": "root",
                    "children": [{
                        "id": "legacyMount",
                        "mount": {"dependency": "legacy"},
                    }],
                },
            }, dependencies=[{"alias": "legacy", "resource": "main"}])
            manifest = json.loads((project / "resources/main/index.json").read_text())
            manifest["routeExports"] = [{"id": "home", "route": "root"}]
            self.write_json(project / "resources/main/index.json", manifest)
            self.write_json(project / "project.json", {
                "version": 1,
                "id": "legacy",
                "defaultResource": "main",
                "resources": [{"path": "resources/main", "prefix": "main"}],
            })

            with self.assertRaisesRegex(ValueError, "dependencies|routeExports|mount"):
                compile_project(project, root / "compiled")

    def test_rejects_unknown_dependency_exports_in_actions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / ".datapath"
            for resource_id in ("shell", "todos"):
                self.create_sqlite_resource(project, resource_id)
            self.configure_frontend_resource(project, "todos", {
                "version": 1,
                "root": {"id": "root", "interface": "main"},
            }, route_exports=[{"id": "home", "route": "root"}])
            self.configure_frontend_resource(project, "shell", {
                "version": 1,
                "root": {
                    "id": "root",
                    "interface": "main",
                    "children": [{
                        "id": "todosMount",
                        "mount": {"dependency": "todos"},
                    }],
                },
            }, dependencies=[{"alias": "todos", "resource": "todos"}])
            self.write_json(project / "resources/shell/ui/main.json", {
                "root": "navigation",
                "elements": {
                    "navigation": {
                        "type": "NavigationItem",
                        "props": {
                            "label": "Missing",
                            "action": {
                                "type": "navigate",
                                "to": {"dependency": "todos", "route": "missing"},
                            },
                        },
                        "children": [],
                    },
                },
            })
            self.write_json(project / "project.json", {
                "version": 1,
                "id": "exports",
                "defaultResource": "shell",
                "resources": [
                    {"path": "resources/shell", "prefix": "shell"},
                    {"path": "resources/todos", "prefix": "todos"},
                ],
            })

            with self.assertRaisesRegex(ValueError, "unsupported fields"):
                compile_project(project, root / "compiled")

    def test_rejects_invalid_cross_resource_mount_graphs(self):
        cases = [
            (
                "unknown dependency",
                [{"alias": "known", "resource": "target"}],
                {"dependency": "missing"},
                "unsupported fields",
            ),
            (
                "unknown resource",
                [{"alias": "target", "resource": "missing"}],
                {"dependency": "target"},
                "unsupported fields",
            ),
        ]
        for name, dependencies, mount, message in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                project = root / ".datapath"
                self.create_sqlite_resource(project, "shell")
                self.create_sqlite_resource(project, "target")
                self.configure_frontend_resource(project, "target", {
                    "version": 1,
                    "root": {"id": "root", "interface": "main"},
                })
                self.configure_frontend_resource(project, "shell", {
                    "version": 1,
                    "root": {
                        "id": "root",
                        "interface": "main",
                        "children": [{"id": "mount", "mount": mount}],
                    },
                }, dependencies=dependencies)
                self.write_json(project / "project.json", {
                    "version": 1,
                    "id": "invalid",
                    "defaultResource": "shell",
                    "resources": [
                        {"path": "resources/shell", "prefix": "shell"},
                        {"path": "resources/target", "prefix": "target"},
                    ],
                })

                with self.assertRaisesRegex(ValueError, message):
                    compile_project(project, root / "compiled")

    def test_rejects_mount_cycles_but_allows_dependency_only_cycles(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / ".datapath"
            for resource_id, dependency in (("alpha", "beta"), ("beta", "alpha")):
                self.create_sqlite_resource(project, resource_id)
                self.configure_frontend_resource(project, resource_id, {
                    "version": 1,
                    "root": {
                        "id": "root",
                        "interface": "main",
                        "children": [{
                            "id": f"{dependency}Mount",
                            "mount": {"dependency": dependency},
                        }],
                    },
                }, dependencies=[{"alias": dependency, "resource": dependency}])
            self.write_json(project / "project.json", {
                "version": 1,
                "id": "cycles",
                "defaultResource": "alpha",
                "resources": [
                    {"path": "resources/alpha", "prefix": "alpha"},
                    {"path": "resources/beta", "prefix": "beta"},
                ],
            })

            with self.assertRaisesRegex(ValueError, "unsupported fields"):
                compile_project(project, root / "compiled")

    def test_combines_resources_into_one_runtime_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / ".datapath"
            output = root / "compiled"
            self.create_resource(project, "news", "hackernews")
            self.create_resource(project, "trends", "hackernews_trends")
            self.write_json(
                project / "project.json",
                {
                    "version": 1,
                    "id": "test",
                    "defaultResource": "news",
                    "resources": [
                        {"path": "resources/news", "prefix": "news"},
                        {"path": "resources/trends", "prefix": "trends"},
                    ],
                },
            )

            # Data-only resources can own GraphQL fields under a different subgraph name.
            self.write_json(project / "resources/trends/hasura/subgraph.json", {
                "name": "metrics", "graphql": {"scope": "aggregates"}, "objects": [],
            })
            compile_project(project, output)

            self.assertEqual(
                (output / "steampipe/plugins.txt").read_text(),
                "hackernews@1.2.0\n",
            )
            connections = json.loads((output / "steampipe/connections.json").read_text())
            self.assertEqual(
                [connection["name"] for connection in connections],
                ["hackernews", "hackernews_trends"],
            )
            self.assertTrue(
                all(connection["plugin"] == "hackernews@1.2.0" for connection in connections)
            )
            subgraphs = json.loads((output / "hasura/subgraphs.json").read_text())
            self.assertEqual([subgraph["name"] for subgraph in subgraphs], ["metrics", "news"])
            frontend = json.loads((output / "frontend/index.json").read_text())
            self.assertEqual(frontend["graphqlResources"], {
                "metrics__aggregates__": {"id": "trends", "scope": "aggregates"},
                "news__test__": {"id": "news", "scope": "test"},
            })
            sql = (output / "steampipe/bootstrap.sql").read_text()
            self.assertIn("public.news_view", sql)
            self.assertIn("public.trends_view", sql)
            schemas = json.loads((output / "form-api/schemas.json").read_text())
            self.assertEqual(sorted(schemas), ["news_event", "trends_event"])
            data_types = json.loads((output / "form-api/data-types.json").read_text())
            self.assertEqual(sorted(data_types), ["news_event", "trends_event"])
            self.assertEqual(data_types["news_event"]["storage"]["path"], "news.sqlite")

    def test_scopes_colliding_form_types_to_their_resources(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / ".datapath"
            output = Path(temporary) / "compiled"
            resources = ("alpha", "beta", "gamma")
            self.write_json(project / "project.json", {
                "version": 1, "id": "test", "defaultResource": "alpha",
                "resources": [
                    {"path": f"resources/{name}", "prefix": name} for name in resources
                ],
            })
            for name in resources:
                self.create_resource(project, name, name)
                manifest = project / f"resources/{name}/index.json"
                index = json.loads(manifest.read_text())
                index["entrypoint"] = {"interface": "main"}
                index["interfaces"] = [{"id": "main", "file": "ui.json"}]
                self.write_json(manifest.parent / "ui.json", {
                    "root": "main", "elements": {"main": {"type": "Main", "props": {}, "children": []}},
                })
                entry = index["dataTypes"][0]
                if name != "gamma":
                    entry["type"] = "shared_event"
                self.write_json(manifest, index)
                self.write_json(manifest.parent / entry["schema"], {
                    "type": "object",
                    "properties": {"type": {"const": entry["type"]}},
                })

            compile_project(project, output)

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

            manifest = project / "resources/alpha/index.json"
            index = json.loads(manifest.read_text())
            index["dataTypes"].append(dict(index["dataTypes"][0], table="other_events"))
            self.write_json(manifest, index)
            with self.assertRaisesRegex(ValueError, "Duplicate data type: alpha:shared_event"):
                compile_project(project, output)

    def test_compiles_a_sqlite_only_project_without_steampipe_plugins(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / ".datapath"
            output = root / "compiled"
            self.create_sqlite_resource(project, "tasks")
            self.write_json(
                project / "project.json",
                {
                    "version": 1,
                    "id": "sqlite-only",
                    "defaultResource": "tasks",
                    "resources": [{"path": "resources/tasks", "prefix": "tasks"}],
                },
            )

            compile_project(project, output)

            self.assertEqual((output / "steampipe/plugins.txt").read_text(), "\n")
            self.assertEqual(
                json.loads((output / "steampipe/connections.json").read_text()),
                [],
            )
            self.assertEqual(
                json.loads((output / "form-api/data-types.json").read_text())["tasks_event"]["storage"]["path"],
                "tasks.sqlite",
            )

    def test_compiles_default_resource_prefixes_and_safe_catalog(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / ".datapath"
            output = root / "compiled"
            self.create_sqlite_resource(project, "alpha")
            self.create_sqlite_resource(project, "beta")
            self.configure_frontend_resource(project, "alpha", {
                "version": 1,
                "root": {"id": "root", "interface": "main"},
            })
            self.configure_frontend_resource(project, "beta", {
                "version": 1,
                "root": {"id": "root", "interface": "main"},
            })
            self.write_json(project / "project.json", {
                "version": 1,
                "id": "catalog",
                "defaultResource": "beta",
                "resources": [
                    {"path": "resources/alpha", "prefix": "reports"},
                    {"path": "resources/beta", "prefix": "home"},
                ],
            })

            compile_project(project, output)

            index = json.loads((output / "frontend/index.json").read_text())
            self.assertEqual(index["defaultResource"], "beta")
            self.assertEqual(index["resources"], [
                {
                    "id": "alpha",
                    "label": "alpha",
                    "file": "resources/alpha.json",
                    "prefix": "reports",
                    "isDefault": False,
                },
                {
                    "id": "beta",
                    "label": "beta",
                    "file": "resources/beta.json",
                    "prefix": "home",
                    "isDefault": True,
                },
            ])
            self.assertNotIn(str(project), json.dumps(index))
            self.assertEqual(
                (output / "frontend/root-redirect.conf").read_text(),
                "location = / { return 307 /home; }\n",
            )

    def test_compiles_an_absolute_external_resource_without_leaking_its_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / ".datapath"
            external_project = root / "external"
            output = root / "compiled"
            self.create_sqlite_resource(external_project, "external")
            self.configure_frontend_resource(external_project, "external", {
                "version": 1,
                "root": {"id": "root", "interface": "main"},
            })
            external = external_project / "resources/external"
            self.write_json(project / "project.json", {
                "version": 1,
                "id": "external-project",
                "defaultResource": "external",
                "resources": [{"path": str(external), "prefix": "external"}],
            })

            compile_project(project, output)

            index = json.loads((output / "frontend/index.json").read_text())
            self.assertEqual(index["defaultResource"], "external")
            self.assertNotIn(str(external), json.dumps(index))

    def test_compiles_all_interfaces_and_resource_routes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / ".datapath"
            output = root / "compiled"
            self.create_sqlite_resource(project, "tasks")
            resource = project / "resources/tasks"
            index = json.loads((resource / "index.json").read_text())
            index.update({
                "entrypoint": {"interface": "main"},
                "interfaces": [
                    {"id": "main", "file": "ui/main.json"},
                    {"id": "details", "file": "ui/details.json"},
                ],
                "queries": [],

                "routing": {"file": "routes.json"},
            })
            self.write_json(resource / "index.json", index)
            self.write_json(resource / "ui/main.json", {"root": "main", "elements": {}})
            self.write_json(resource / "ui/details.json", {"root": "details", "elements": {}})
            routes = {
                "version": 1,
                "root": {
                    "id": "root",
                    "interface": "main",
                    "search": {
                        "interval": {
                            "type": "enum",
                            "values": ["1h", "24h"],
                            "default": "24h",
                        },
                    },
                    "children": [
                        {"id": "details", "path": ":todoId", "interface": "details"},
                    ],
                },
            }
            self.write_json(resource / "routes.json", routes)
            self.write_json(project / "project.json", {
                "version": 1,
                "id": "routing",
                "defaultResource": "tasks",
                "resources": [{"path": "resources/tasks", "prefix": "tasks"}],
            })

            compile_project(project, output)

            compiled = json.loads((output / "frontend/resources/tasks.json").read_text())
            self.assertEqual(list(compiled["interfaces"]), ["main", "details"])
            self.assertEqual(compiled["routes"], routes)

    def test_rejects_incompatible_public_search_parameters_across_resources(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / ".datapath"
            output = root / "compiled"
            for resource_id, declaration in (
                ("tasks", {"type": "string"}),
                ("reports", {"type": "integer"}),
            ):
                self.create_sqlite_resource(project, resource_id)
                self.configure_frontend_resource(project, resource_id, {
                    "version": 1,
                    "root": {
                        "id": "root",
                        "interface": "main",
                        "search": {"filter": declaration},
                    },
                })
            self.write_json(project / "project.json", {
                "version": 1,
                "id": "routing",
                "defaultResource": "tasks",
                "resources": [
                    {"path": "resources/tasks", "prefix": "tasks"},
                    {"path": "resources/reports", "prefix": "reports"},
                ],
            })

            with self.assertRaisesRegex(
                ValueError,
                "Incompatible public search parameter 'filter'.*reports.*tasks",
            ):
                compile_project(project, output)

    def test_rejects_action_reference_scope_not_declared_by_component_prop(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / ".datapath"
            output = root / "compiled"
            self.create_sqlite_resource(project, "tasks")
            resource = project / "resources/tasks"
            index = json.loads((resource / "index.json").read_text())
            index.update({
                "entrypoint": {"interface": "main"},
                "interfaces": [{"id": "main", "file": "ui/main.json"}],
                "queries": [],

            })
            self.write_json(resource / "index.json", index)
            self.write_json(resource / "ui/main.json", {
                "root": "navigation",
                "elements": {
                    "navigation": {
                        "type": "NavigationItem",
                        "props": {
                            "label": "Details",
                            "action": {
                                "type": "navigate",
                                "to": {
                                    "route": "details",
                                    "params": {
                                        "todoId": {"$context": ["row", "uuid"]},
                                    },
                                },
                            },
                        },
                        "children": [],
                    },
                },
            })
            self.write_json(project / "project.json", {
                "version": 1,
                "id": "action-context",
                "defaultResource": "tasks",
                "resources": [{"path": "resources/tasks", "prefix": "tasks"}],
            })

            with self.assertRaisesRegex(
                ValueError,
                r"navigation.*props\.action\.to\.params\.todoId\.\$context.*row",
            ):
                compile_project(project, output)

    def test_rejects_a_routing_file_that_escapes_the_resource(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / ".datapath"
            output = root / "compiled"
            self.create_sqlite_resource(project, "tasks")
            resource = project / "resources/tasks"
            index = json.loads((resource / "index.json").read_text())
            index.update({
                "entrypoint": {"interface": "main"},
                "interfaces": [{"id": "main", "file": "ui/main.json"}],
                "queries": [],

                "routing": {"file": "../routes.json"},
            })
            self.write_json(resource / "index.json", index)
            self.write_json(resource / "ui/main.json", {"root": "main", "elements": {}})
            self.write_json(project / "project.json", {
                "version": 1,
                "id": "routing",
                "defaultResource": "tasks",
                "resources": [{"path": "resources/tasks", "prefix": "tasks"}],
            })

            with self.assertRaisesRegex(ValueError, "escapes resource directory"):
                compile_project(project, output)

    def test_rejects_composed_graphql_name_collisions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "project"
            self.create_resource(project, "news", "hackernews")
            self.write_json(project / "project.json", {
                "version": 1,
                "id": "composition",
                "defaultResource": "news",
                "resources": [{"path": "resources/news", "prefix": "news"}],
            })
            subgraph = project / "resources/news/hasura/subgraph.json"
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
                compile_project(project, root / "compiled")


if __name__ == "__main__":
    unittest.main()
