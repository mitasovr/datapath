import json
import tempfile
import unittest
from pathlib import Path
import sys


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from compile_resources import compile_project, compile_projects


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
                "steampipe": "steampipe/plugin.json",
                "sql": ["sql/view.sql"],
                "hasura": "hasura/subgraph.json",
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
            {"name": resource_id, "objects": []},
        )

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
                    "resources": [
                        {"path": "resources/news"},
                        {"path": "resources/trends"},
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

    def test_combines_multiple_projects_and_rejects_resource_collisions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "first"
            second = root / "second"
            self.create_resource(first, "news", "hackernews")
            self.create_resource(second, "trends", "hackernews_trends")
            self.write_json(first / "project.json", {
                "version": 1, "id": "first", "resources": [{"path": "resources/news"}],
            })
            self.write_json(second / "project.json", {
                "version": 1, "id": "second", "resources": [{"path": "resources/trends"}],
            })

            output = root / "compiled"
            compile_projects([first, second], output)
            resources = json.loads((output / "resources.json").read_text())
            self.assertEqual([item["id"] for item in resources], ["news", "trends"])

            collision = root / "collision"
            self.create_resource(collision, "news", "other_news")
            self.write_json(collision / "project.json", {
                "version": 1, "id": "collision", "resources": [{"path": "resources/news"}],
            })
            with self.assertRaisesRegex(ValueError, "Duplicate resource id"):
                compile_projects([first, collision], output)
            self.assertEqual(
                [item["id"] for item in json.loads((output / "resources.json").read_text())],
                ["news", "trends"],
            )


if __name__ == "__main__":
    unittest.main()
