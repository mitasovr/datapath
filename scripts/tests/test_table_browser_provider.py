"""Verify the table browser compiles without a registered provider."""

import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
PROJECT = ROOT / "examples/basic/.datapath"
BROWSER = PROJECT / "resources/table_browser"
COMPILER = ROOT / "runtime/data/scripts/compile_resources.py"


def read(path):
    return json.loads(path.read_text())


class TableBrowserProviderTest(unittest.TestCase):
    def compile(self, *additional_resources, fields=None):
        with tempfile.TemporaryDirectory() as work:
            workspace = Path(work)
            project = workspace / ".datapath"
            shutil.copytree(BROWSER, project / "resources/table_browser")
            metadata = project / "resources/metadata"
            metadata.mkdir()
            (metadata / "index.json").write_text(json.dumps({
                "manifestVersion": 1, "version": "0.1.0", "id": "metadata", "hasura": "subgraph.json",
            }))
            (metadata / "subgraph.json").write_text(json.dumps({
                "name": "metadata", "graphql": {"scope": "test"}, "objects": [],
            }))
            for resource in additional_resources:
                folder = project / "resources" / resource
                folder.mkdir()
                (folder / "index.json").write_text(json.dumps({"manifestVersion": 1, "version": "0.1.0", "id": resource}))
            (project / "project.json").write_text(json.dumps({
                "version": 1,
                "defaultResource": "table_browser",
                "resources": [
                    {"path": "resources/table_browser", "prefix": "tables",
                     **({"workerQueryFields": fields} if fields is not None else {})},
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
        browser = next(item for item in bindings if item["path"] == "resources/table_browser")
        self.assertEqual(browser["prefix"], "tables")
        self.assertCountEqual(browser["workerQueryFields"], [
            "tasktracker__tasks__browse_table", "uploader__files__browse_table",
            "personal_budget__budget__browse_table", "hacker_news__hackernews__browse_table",
        ])
        self.assertFalse(any("workerQueryFields" in item for item in bindings if item != browser))
        self.assertFalse((PROJECT / "compositions/table_browser").exists())
        self.assertFalse((BROWSER / "templates").exists())

    def test_compiler_passes_only_project_grants(self):
        field = "warehouse__items__browse_table"
        self.assertNotIn("workerQueryFields", self.compile())
        self.assertEqual(self.compile(fields=[field])["workerQueryFields"], [field])
        for invalid in [["__schema"], ["warehouse*"], [field, field], field]:
            with self.subTest(fields=invalid), self.assertRaisesRegex(AssertionError, "workerQueryFields must list"):
                self.compile(fields=invalid)

    def test_browser_sources_and_bundle_do_not_embed_granted_providers(self):
        bindings = read(PROJECT / "project.json")["resources"]
        browser = next(item for item in bindings if item["path"] == "resources/table_browser")
        self.assertTrue((BROWSER / "ui/bundle.js").is_file())
        for field in browser["workerQueryFields"]:
            resource = field.split("__")[0]
            name = r"[ _-]?".join(map(re.escape, resource.split("_")))
            for path in (BROWSER / "ui").rglob("*"):
                if path.is_file():
                    with self.subTest(asset=path.name, provider=resource):
                        self.assertIsNone(re.search(rf"\b{name}(?:__|\b)", path.read_text(), re.I))

    def test_browser_is_independent_of_installed_resources(self):
        browser = self.compile()
        self.assertEqual(browser, self.compile("warehouse", "orders"))
        self.assertEqual(browser["queries"], {})

        self.assertTrue(browser["ui"]["source"])
        self.assertTrue(browser["ui"]["styles"])
        browse, = browser["routes"]["root"]["children"]
        self.assertEqual(browse["path"], "sources/:resource/:table")
        self.assertNotIn("interface", browse)

    def test_browse_routes_preserve_sort_filters_hidden_columns_and_wide_roles(self):
        search = self.compile()["routes"]["root"]["search"]
        self.assertEqual(search["layout"], {"type": "enum", "values": ["physical", "wide"], "default": "physical"})
        for name in ("pivotRow", "pivotField", "pivotVersion", "pivotValue"):
            self.assertEqual(search[name]["type"], "string")
        for name in ("pivotOrder", "browseOrder", "browseFilters", "hiddenColumn", "browseOpen"):
            self.assertEqual(search[name], {"type": "array", "items": {"type": "string"}, "default": []})
