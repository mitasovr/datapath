"""Verify the reusable browser and provider registration in an isolated project."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "examples/ui-vega/.datapath/resources/table_browser"
COMPILER = ROOT / "runtime/data/scripts/compile_resources.py"
HELPER = ROOT / "scripts/register_table_browser_provider.py"


def read(path):
    return json.loads(path.read_text())


def files(folder):
    return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


class TableBrowserProviderTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.workspace = Path(work.name)
        self.project = self.workspace / ".datapath"
        self.template = self.project / "resources/table_browser"
        shutil.copytree(TEMPLATE, self.template)
        metadata = self.project / "resources/metadata"
        metadata.mkdir()
        (metadata / "index.json").write_text(json.dumps({
            "version": 1, "id": "metadata", "hasura": "subgraph.json",
        }))
        (metadata / "subgraph.json").write_text(json.dumps({"name": "metadata", "graphql": {"scope": "test"}, "objects": []}))
        (self.project / "project.json").write_text(json.dumps({
            "version": 1,
            "defaultResource": "table_browser",
            "resources": [
                {"path": "resources/metadata", "prefix": "metadata"},
                {"path": "resources/table_browser", "prefix": "tables"},
            ],
        }))

    def register(self, *args, provider="warehouse", label="Warehouse",
                 prefix="warehouse__stock__", table_bool_exp="Warehouse__Stock__BrowseTableBoolExp"):
        return subprocess.run([
            sys.executable, "-B", str(HELPER), "--project", str(self.project),
            "--provider", provider, "--label", label,
            "--graphql-prefix", prefix, "--table-bool-exp", table_bool_exp, *args,
        ], capture_output=True, text=True)

    def compile(self):
        output = self.workspace / "compiled"
        result = subprocess.run([
            sys.executable, "-B", str(COMPILER), "--project", str(self.project), "--output", str(output),
        ], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return read(output / "frontend/resources/table_browser.json")

    def test_browser_compiles_without_any_provider(self):
        browser = self.compile()
        self.assertEqual(browser["queries"], {})
        self.assertFalse(browser["routes"]["root"]["children"])
        self.assertFalse(any(
            element["type"] == "Query" for element in browser["interface"]["elements"].values()
        ))

    def test_first_and_additional_providers_use_the_same_template(self):
        template = files(self.template)
        result = self.register("--table-alias", "old_stock=stock", "--record-key-column", "stock=stock_code")
        self.assertEqual(result.returncode, 0, result.stderr)
        composition = self.project / "compositions/table_browser"
        generated = files(composition)
        result = self.register()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(files(composition), generated)

        result = self.register("--route-at-root", provider="orders", label="Orders",
                               prefix="orders__sales__", table_bool_exp="Orders__Sales__BrowseTableBoolExp")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(files(self.template), template)

        browser = self.compile()
        queries = browser["queries"]
        self.assertEqual(set(queries), {"physical", "warehouse__physical"})
        for query_id, scope, type_name in (
            ("physical", "orders__sales__", "Orders__Sales__BrowseTableBoolExp"),
            ("warehouse__physical", "warehouse__stock__", "Warehouse__Stock__BrowseTableBoolExp"),
        ):
            query = queries[query_id]
            self.assertIn(f"{scope}browse_table", query["document"])
            self.assertIn(type_name, query["document"])
            self.assertEqual(query["document"].count("records:"), 1)
            for column in ("row_count", "cell_type", "cell_value", "column_ordinal", "row_ordinal"):
                self.assertIn(column, query["document"])
            self.assertEqual(query["smokeVariables"]["where"], {"kind": {"_eq": "table"}})

        routes = {route["id"]: route for route in browser["routes"]["root"]["children"]}
        self.assertEqual(routes["browse"]["path"], ":table")
        warehouse = routes["browse_warehouse"]
        self.assertEqual(warehouse["path"], "sources/warehouse/:table")
        view = browser["interfaces"][warehouse["interface"]]
        self.assertEqual(view["elements"][view["root"]]["props"], {
            "queryPrefix": "warehouse__", "browseRoute": "browse_warehouse",
            "tableAliases": {"old_stock": "stock"}, "recordKeyColumns": {"stock": "stock_code"},
        })
        catalog = browser["interface"]["elements"]
        self.assertEqual(catalog["warehouse__details1"]["props"]["label"], "Warehouse")
        query_props = catalog["warehouse__query2"]["props"]
        self.assertEqual(query_props["queryId"], "warehouse__physical")
        self.assertEqual(query_props["resultSelector"], ["data", "records"])
        self.assertEqual(query_props["variables"]["where"], {"kind": {"_eq": "table"}})
        destination = catalog["warehouse__actionbutton6"]["props"]["action"]["to"]
        self.assertEqual(destination, {
            "route": "browse_warehouse",
            "params": {"table": {"$context": ["dataset", "table_name"]}},
        })

    def test_provider_named_home_has_its_own_table_view(self):
        result = self.register(provider="home")
        self.assertEqual(result.returncode, 0, result.stderr)
        browser = self.compile()
        view = browser["interfaces"]["main_home"]
        self.assertEqual(view["elements"][view["root"]]["type"], "TableBrowser")

    def test_second_root_provider_is_rejected_without_writing(self):
        self.assertEqual(self.register("--route-at-root").returncode, 0)
        before = files(self.project)
        result = self.register("--route-at-root", provider="orders")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Only one provider", result.stderr)
        self.assertEqual(files(self.project), before)

    def test_browse_routes_preserve_order_filters_and_hidden_columns(self):
        search = read(self.template / "routes.json")["root"]["search"]
        for name in ("browseOrder", "browseFilters", "hiddenColumn"):
            self.assertEqual(search.get(name), {
                "type": "array", "items": {"type": "string"}, "default": [],
            })

    def test_invalid_provider_is_rejected_without_writing(self):
        before = files(self.project)
        result = self.register(provider="../wrong")
        self.assertEqual(result.returncode, 2)
        self.assertIn("lowercase identifier", result.stderr)
        self.assertEqual(files(self.project), before)
