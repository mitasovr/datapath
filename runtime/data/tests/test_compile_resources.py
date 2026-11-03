import json
import tempfile
import unittest
from pathlib import Path
import sys


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from compile_resources import compile_project


class CompileResourcesTest(unittest.TestCase):
    def write_json(self, path: Path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def create_resource(self, project: Path, resource_id: str, connection_name: str):
        resource = project / "resources" / resource_id
        self.write_json(
            resource / "index.json",
            {
                "version": 1,
                "id": resource_id,
                "schemas": [
                    {"id": f"{resource_id}_event", "file": "schemas/event.json"},
                ],
                "storage": {"driver": "sqlite", "path": f"{resource_id}.sqlite"},
                "dataTypes": ["data-types/event.json"],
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
            resource / "data-types/event.json",
            {
                "type": f"{resource_id}_event",
                "schema": "schemas/event.json",
                "table": f"{resource_id}_events",
            },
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
        self.write_json(
            resource / "index.json",
            {
                "version": 1,
                "id": resource_id,
                "schemas": [
                    {"id": f"{resource_id}_event", "file": "schemas/event.json"},
                ],
                "storage": {"driver": "sqlite", "path": f"{resource_id}.sqlite"},
                "dataTypes": ["data-types/event.json"],
                "hasura": "hasura/subgraph.json",
            },
        )
        self.write_json(
            resource / "schemas/event.json",
            {"type": "object", "properties": {"type": {"const": f"{resource_id}_event"}}},
        )
        self.write_json(
            resource / "data-types/event.json",
            {
                "type": f"{resource_id}_event",
                "schema": "schemas/event.json",
                "table": f"{resource_id}_events",
            },
        )
        self.write_json(
            resource / "hasura/subgraph.json",
            {"name": resource_id, "graphql": {"scope": "test"}, "objects": []},
        )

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
            "visualizations": [],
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
            self.assertEqual([subgraph["name"] for subgraph in subgraphs], ["news", "trends"])
            sql = (output / "steampipe/bootstrap.sql").read_text()
            self.assertIn("public.news_view", sql)
            self.assertIn("public.trends_view", sql)
            schemas = json.loads((output / "form-api/schemas.json").read_text())
            self.assertEqual(sorted(schemas), ["news_event", "trends_event"])
            data_types = json.loads((output / "form-api/data-types.json").read_text())
            self.assertEqual(sorted(data_types), ["news_event", "trends_event"])
            self.assertEqual(data_types["news_event"]["storage"]["path"], "news.sqlite")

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
                "visualizations": [],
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
                "visualizations": [],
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
                "visualizations": [],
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
