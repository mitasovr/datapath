"""Offline catalog and graph checks, independent of any running project."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

RUNTIME = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RUNTIME))
V = "1.0.0"


def mounted(schema):
    return {
        "storage": {"driver": "duckdb", "path": "local.duckdb",
                    "restMounts": [{"restConnection": "stream", "schema": schema}]},
        "restConnections": {"stream": {"restConnector": "api"}},
        "restConnectors": {"api": {"file": "rest/api.json"}},
    }


class ResourceGraphTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.catalog = Path(work.name)

    def write(self, name, **fields):
        path = self.catalog / name / "index.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"manifestVersion": 1, "id": name, "version": V, **fields}))
        return path

    def resolve(self, root="shop"):
        from contracts.resource_graph import resolve_graph
        return resolve_graph(self.catalog, root)

    def cli(self, root):
        return subprocess.run([
            sys.executable, RUNTIME / "cli/datapath.py", "resources", "resolve",
            "--catalog", self.catalog, "--root", root, "--json",
        ], text=True, capture_output=True, cwd=self.catalog)

    def test_cli_standalone_by_manifest_id_without_a_project(self):
        self.write("folder", id="shop", version="0.2.0-rc.1+build.03")
        ok = self.cli("shop")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertEqual(json.loads(ok.stdout), {
            "root": "shop", "resources": [
                {"id": "shop", "version": "0.2.0-rc.1+build.03",
                 "path": "folder", "dependencies": {}}
            ]
        })
        bad = self.cli("folder")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("folder", json.loads(bad.stdout)["error"])
        self.assertEqual(sorted(p.name for p in self.catalog.iterdir()), ["folder"])

    def test_diamond_and_removal_without_ui_or_grants(self):
        self.write("shop", dependencies={"right": V, "left": V})
        self.write("right", dependencies={"shared": V})
        self.write("left", dependencies={"shared": V})
        self.write("shared", ui={"script": "ui/app.js"}, queries=[], **mounted("feed"))
        self.write("unused", dependencies={"missing": V}, **mounted("feed"))
        self.write("legacy", version=None)
        result = self.resolve()
        self.assertEqual([x["id"] for x in result["resources"]], ["left", "right", "shared", "shop"])
        self.assertEqual(result["resources"][-1]["dependencies"], {"left": V, "right": V})
        self.write("shop", dependencies={"left": V, "right": V})
        self.assertEqual(json.dumps(result), json.dumps(self.resolve()))
        self.write("shop", dependencies={"left": V})
        self.assertEqual([x["id"] for x in self.resolve()["resources"]], ["left", "shared", "shop"])
        self.write("left")
        self.assertEqual([x["id"] for x in self.resolve()["resources"]], ["left", "shop"])
        self.assertEqual(len(self.resolve("right")["resources"]), 2)

    def test_incompatible_pins_even_when_first_pin_is_unavailable(self):
        self.write("shop", dependencies={"right": V, "left": V})
        self.write("left", dependencies={"auth": "2.0.0"})
        self.write("right", dependencies={"auth": V})
        for installed in (V, "2.0.0", "3.0.0"):
            self.write("auth", version=installed)
            with self.subTest(installed=installed), self.assertRaises(ValueError) as error:
                self.resolve()
            self.assertIn("shop -> left -> auth 2.0.0", str(error.exception))
            self.assertIn("shop -> right -> auth 1.0.0", str(error.exception))

    def test_missing_and_unavailable_release(self):
        self.write("shop", dependencies={"cart": V})
        self.write("cart", dependencies={"tax": "1.0.0+us"})
        with self.assertRaisesRegex(ValueError, r"shop -> cart -> tax 1.0.0\+us"):
            self.resolve()
        self.write("tax", version="1.0.0+eu")
        with self.assertRaisesRegex(ValueError, r"shop -> cart -> tax 1.0.0\+us.*1.0.0\+eu"):
            self.resolve()
        self.write("tax").write_text('{"id":"tax","manifestVersion":1}')
        with self.assertRaisesRegex(ValueError, "shop -> cart -> tax.*version"):
            self.resolve()

    def test_cycle_includes_root_and_closing_edge(self):
        self.write("shop", dependencies={"a": V})
        self.write("a", dependencies={"b": V})
        self.write("b", dependencies={"a": V})
        with self.assertRaisesRegex(ValueError, "shop -> (a -> b -> a|a -> b -> a -> b)"):
            self.resolve()
        self.write("shop", dependencies={"shop": V})
        with self.assertRaisesRegex(ValueError, "shop -> shop"):
            self.resolve()

    def test_back_edge_to_root_never_attributes_a_pin_to_the_root(self):
        self.write("shop", dependencies={"a": V, "b": V})
        self.write("a", dependencies={"shop": "2.0.0"})
        self.write("b", dependencies={"shop": "3.0.0"})
        with self.assertRaisesRegex(ValueError, "cycle: shop -> a -> shop"):
            self.resolve()

    def test_mount_must_reference_a_declared_connection(self):
        spec = mounted("feed")
        spec["storage"]["restMounts"][0]["restConnection"] = "missing"
        self.write("shop", **spec)
        with self.assertRaisesRegex(ValueError, "shop.*mount reference"):
            self.resolve()
        self.write("shop", **{**spec, "storage": {"driver": "sqlite", "path": "file.sqlite"}})
        with self.assertRaisesRegex(ValueError, "shop.*REST"):
            self.resolve()

    def test_example_catalog(self):
        from contracts.resource_graph import resolve_graph
        graph = resolve_graph(RUNTIME.parent / "examples/resource-catalog", "shop")
        self.assertEqual([x["id"] for x in graph["resources"]], ["auth", "cart", "payments", "shop"])

    def test_duplicate_identity_and_duplicate_json_pin(self):
        self.write("shop")
        other = self.write("other", id="shop", version="2.0.0")
        with self.assertRaisesRegex(ValueError, "Duplicate.*shop.*other/index.json.*shop/index.json"):
            self.resolve()
        other.write_text('{"id":"other","manifestVersion":1,"version":"1.0.0",'
                         '"dependencies":{"shop":"1.0.0","shop":"2.0.0"}}')
        with self.assertRaisesRegex(ValueError, "other/index.json.*Duplicate"):
            self.resolve("other")

    def test_invalid_declarations(self):
        cases = [{"manifestVersion": v} for v in (True, 1.0, "1", 2)]
        for bad in (None, 1, "", "1.x", "^1.0.0", "01.2.3", "1.0.0-01", "1.0.0+", "1.0.0\n"):
            cases.extend([{"version": bad}, {"dependencies": {"peer": bad}}])
        cases.extend([{"dependencies": v} for v in ([], None, {"../peer": V}, {"Peer": V})])
        cases.append({"resourceVersion": V})
        cases.append({"workerQueryFields": ["forbidden"]})
        for fields in cases:
            self.write("shop", **fields)
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, next(iter(fields))):
                self.resolve()

    def test_schema_claims_across_branches(self):
        self.write("shop", dependencies={"left": V, "right": V})
        self.write("left", dependencies={"cart": V})
        self.write("right", **mounted("FEED"))
        self.write("cart", **mounted("feed"))
        with self.assertRaises(ValueError) as error:
            self.resolve()
        self.assertIn("feed", str(error.exception).lower())
        self.assertIn("shop -> left -> cart", str(error.exception))
        self.assertIn("shop -> right", str(error.exception))
        self.assertIn("stream", str(error.exception))
        self.write("right", **mounted("dp_cart"))
        with self.assertRaisesRegex(ValueError, "dp_cart.*managed"):
            self.resolve()
        journal = {"storage": {"driver": "duckdb", "path": "events.duckdb"},
                   "dataTypes": [{"type": "item", "schema": "item.json", "table": "items"}]}
        self.write("cart", **journal)
        with self.assertRaisesRegex(ValueError, "dp_cart.*managed"):
            self.resolve()
        self.write("cart", storage=journal["storage"])
        self.resolve()  # Read-only files do not claim a managed schema.
        self.write("cart", **journal)
        self.write("right", **journal)
        self.resolve()  # Equal table names in different schemas are independent.

    def test_reserved_names_and_same_owner_mounts(self):
        self.write("shop", dependencies={"api": V})
        for name in ("PROJECT", "main", "Temp", "information_schema", "pg_catalog", "system"):
            self.write("api", **mounted(name))
            with self.subTest(name=name), self.assertRaises(ValueError) as error:
                self.resolve()
            for word in ("reserved", name, "shop -> api"):
                self.assertIn(word.lower(), str(error.exception).lower())
        spec = mounted("feed")
        spec["storage"]["restMounts"].append({"restConnection": "second", "schema": "feed"})
        spec["restConnections"]["second"] = {"restConnector": "api"}
        self.write("api", **spec)
        with self.assertRaisesRegex(ValueError, "feed.*stream.*second"):
            self.resolve()
