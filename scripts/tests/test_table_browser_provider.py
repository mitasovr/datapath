"""Verify the table browser compiles without a registered provider."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
PROJECT = ROOT / "examples/ui-vega/.datapath"
BROWSER = PROJECT / "resources/table_browser"
COMPILER = ROOT / "runtime/data/scripts/compile_resources.py"


def read(path):
    return json.loads(path.read_text())


class TableBrowserProviderTest(unittest.TestCase):
    def compile(self, *additional_resources):
        with tempfile.TemporaryDirectory() as work:
            workspace = Path(work)
            project = workspace / ".datapath"
            shutil.copytree(BROWSER, project / "resources/table_browser")
            metadata = project / "resources/metadata"
            metadata.mkdir()
            (metadata / "index.json").write_text(json.dumps({
                "version": 1, "id": "metadata", "hasura": "subgraph.json",
            }))
            (metadata / "subgraph.json").write_text(json.dumps({
                "name": "metadata", "graphql": {"scope": "test"}, "objects": [],
            }))
            for resource in additional_resources:
                folder = project / "resources" / resource
                folder.mkdir()
                (folder / "index.json").write_text(json.dumps({"version": 1, "id": resource}))
            (project / "project.json").write_text(json.dumps({
                "version": 1,
                "defaultResource": "table_browser",
                "resources": [
                    {"path": "resources/table_browser", "prefix": "tables"},
                    {"path": "resources/metadata", "prefix": "metadata"},
                    *[{"path": f"resources/{name}", "prefix": name} for name in additional_resources],
                ],
            }))
            output = workspace / "compiled"
            result = subprocess.run([
                sys.executable, "-B", str(COMPILER), "--project", str(project), "--output", str(output),
            ], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return read(output / "frontend/resources/table_browser.json")

    def test_example_mounts_the_reusable_browser_directly(self):
        bindings = read(PROJECT / "project.json")["resources"]
        self.assertIn({"path": "resources/table_browser", "prefix": "tables"}, bindings)
        self.assertFalse((PROJECT / "compositions/table_browser").exists())
        self.assertFalse((BROWSER / "templates").exists())

    def test_browser_is_independent_of_installed_resources(self):
        browser = self.compile()
        self.assertEqual(browser, self.compile("warehouse", "orders"))
        self.assertEqual(browser["queries"], {})

        catalog = browser["interface"]["elements"]
        discover, tables = [element["props"] for element in catalog.values()
                            if element["type"] == "TableBrowserQuery"]
        self.assertEqual(discover, {"mode": "discover", "as": "resources"})
        self.assertEqual(catalog["resources"]["props"]["items"], {"$context": ["resources"]})
        self.assertEqual(tables, {
            "mode": "query", "resource": {"$context": ["source", "id"]},
            "variables": {"where": {"kind": {"_eq": "table"}}}, "as": "tables",
        })
        self.assertEqual(catalog["emptyTables"]["props"]["value"], {
            "$if": [{"$eq": [{"$context": ["tables", "length"]}, 0]}, "No tables are published.", None],
        })
        self.assertEqual(catalog["openTable"]["props"]["action"]["to"], {
            "route": "browse",
            "params": {
                "resource": {"$context": ["source", "id"]},
                "table": {"$context": ["table", "table_name"]},
            },
        })

        browse, = browser["routes"]["root"]["children"]
        self.assertEqual(browse["path"], "sources/:resource/:table")
        view = browser["interfaces"][browse["interface"]]
        query = view["elements"][view["root"]]
        self.assertEqual(query["type"], "TableBrowserQuery")
        self.assertEqual(query["props"], {
            "mode": "query",
            "resource": {"$context": ["parameters", "resource"]},
            "table": {"$context": ["parameters", "table"]},
        })
        components = [element["type"] for element in view["elements"].values()]
        self.assertIn("TableBrowser", components)

    def test_catalog_renders_a_separate_table_for_each_resource(self):
        elements = self.compile()["interface"]["elements"]
        self.assertEqual(elements["resources"]["children"], ["tableQuery"])
        self.assertIn("resourceTable", elements["tableQuery"]["children"])
        self.assertEqual(elements["resourceTable"]["type"], "Table")
        self.assertEqual(elements["resourceHeader"]["type"], "TableHeader")
        self.assertEqual(elements["resourceHeader"]["children"], ["resourceLabel"])
        self.assertEqual(elements["resourceLabel"]["props"]["value"], {"$context": ["source", "id"]})
        self.assertEqual(elements["tables"]["children"], ["tableRow"])
        self.assertEqual(elements["tableRow"]["type"], "TableRow")

    def test_browse_routes_preserve_sort_filters_hidden_columns_and_wide_roles(self):
        search = self.compile()["routes"]["root"]["search"]
        self.assertEqual(search["layout"], {"type": "enum", "values": ["physical", "wide"], "default": "physical"})
        for name in ("pivotRow", "pivotField", "pivotVersion", "pivotValue"):
            self.assertEqual(search[name]["type"], "string")
        for name in ("pivotOrder", "browseOrder", "browseFilters", "hiddenColumn"):
            self.assertEqual(search[name], {"type": "array", "items": {"type": "string"}, "default": []})
