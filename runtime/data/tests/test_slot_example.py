"""Compile the checked-in shop and three optional provider combinations."""

import csv
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

RUNTIME = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RUNTIME / "data/scripts"))
from compile_resources import compile_application

EXAMPLE = RUNTIME.parent / "examples/shop"
SHOP = EXAMPLE / "app"


def read(path):
    return json.loads(path.read_text())


class SlotExampleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve()

    def test_seed_matches_the_original_ordered_variants_and_only_products_are_published(self):
        seed = (SHOP / "dbt/seeds/catalog.csv").read_text()
        rows = list(csv.DictReader(seed.splitlines()))
        self.assertEqual(len(rows), 100)
        self.assertEqual(len({row["product_id"] for row in rows}), 100)
        self.assertEqual(sum(int(row["featured"]) for row in rows), 10)
        # Snapshot of the former JSX generator including order, colors, stripes and prices.
        self.assertEqual(hashlib.sha256(seed.encode()).hexdigest(),
                         "e3547b7f71a3d7f292efbfdac704dcb58d40e01622133008379d45e1868cd30b")
        manifest = read(SHOP / "index.json")
        self.assertNotIn("dataTypes", manifest)
        self.assertNotIn("storage", manifest)
        objects = read(SHOP / manifest["hasura"])["objects"]
        models = [o["definition"] for o in objects if o["kind"] == "ModelPermissions"]
        self.assertEqual(models, [{"modelName": "products", "permissions": [
            {"role": "reader", "select": {"filter": None}}]}])
        bundle = (SHOP / manifest["ui"]["script"]).read_text()
        self.assertIn("shop__catalog__products", bundle)
        for token in ("Tide-mug-stripe", "Tide", "#254f70", "basket__current__", "basket_change"):
            self.assertNotIn(token, bundle)

    def test_only_the_requested_providers_are_reachable_with_the_same_shop_ui(self):
        original = read(SHOP / "index.json")
        pins = original["dependencies"]
        self.assertCountEqual(pins, ["basket", "offers"])
        for variant, peers in (("none", []), ("basket", ["basket"]), ("offers", ["offers"]),
                               ("both", ["basket", "offers"])):
            with self.subTest(variant=variant):
                root = SHOP
                if variant != "both":
                    root = shutil.copytree(SHOP, self.directory / variant)
                    manifest = {**original, "dependencies": {name: pins[name] for name in peers}}
                    (root / "index.json").write_text(json.dumps(manifest))
                out = self.directory / "compiled" / variant
                compile_application(root, out, "shop", "slot_example", EXAMPLE)
                front = out / "frontend"
                index = read(front / "index.json")
                self.assertEqual(index["defaultResource"], "shop")
                self.assertCountEqual(index["applicationIds"], ["shop", *peers])
                owners = {"shop__catalog__": {"id": "shop", "scope": "catalog"}}
                shop = read(out / "duckdb/shop.json")
                self.assertEqual(shop["ownerSchema"], "dp_shop")
                self.assertFalse(shop["journals"])
                if "basket" in peers:
                    owners["basket__current__"] = {"id": "basket", "scope": "current"}
                    registry = read(out / "duckdb/basket.json")
                    self.assertEqual(registry["ownerSchema"], "dp_basket")
                    self.assertEqual(registry["journals"], {"basket_change": {
                        "table": "changes", "columns": ["operation", "product_id", "product_name", "quantity"]}})
                else:
                    self.assertFalse((out / "duckdb/basket.json").exists())
                self.assertEqual(index["graphqlResources"], owners)
                self.assertCountEqual(index["slotRegistry"]["product.actions"]["providers"], peers)
                for slot in ("header.right", "basket.count", "basket.items"):
                    self.assertEqual(index["slotRegistry"][slot], {
                        "hosts": ["shop"], "providers": ["basket"] if "basket" in peers else [],
                    })
                self.assertCountEqual([row["id"] for row in index["resources"]], ["shop", *peers])
                for row in index["resources"]:
                    if row["id"] == "shop":
                        self.assertEqual(row["prefix"], "")
                    else:
                        self.assertNotIn("prefix", row)
                    self.assertEqual(row["isDefault"], row["id"] == "shop")
                    package = read(front / row["file"])
                    self.assertFalse(package.get("workerQueryFields"))
                    forms = {"basket": ["basket_change"]}
                    self.assertEqual(package.get("workerFormTypes", []), forms.get(row["id"], []))
                    name = row["id"]
                    source = SHOP if name == "shop" else EXAMPLE / name / pins[name]
                    ui = read(source / "index.json")["ui"]
                    for key, field in (("script", "source"), ("styles", "styles")):
                        self.assertEqual(package["ui"][field].encode(), (source / ui[key]).read_bytes())

                snapshot = read(front / read(front / "revision.json")["index"])
                self.assertEqual([r["id"] for r in snapshot["resources"] if "prefix" in r], ["shop"])

    def test_service_names_are_not_routes_for_ui_dependencies(self):
        for name in ("api", "assets", "graphql", "health", "runtime"):
            with self.subTest(name=name):
                root = self.directory / name
                peer = root / "store" / name / "1.0.0"
                peer.mkdir(parents=True)
                manifest = {"manifestVersion": 1, "version": "1.0.0"}
                (root / "index.json").write_text(json.dumps({
                    **manifest, "id": "shell", "dependencies": {name: "1.0.0"}}))
                (peer / "index.json").write_text(json.dumps({
                    **manifest, "id": name, "ui": {"script": "app.js"}}))
                (peer / "app.js").write_text("document.body.textContent = 'Private'")
                out = self.directory / ("out-" + name)
                compile_application(root, out, "shell", "slot_example", root / "store")
                front = out / "frontend"
                by_id = {r["id"]: r for r in read(front / "index.json")["resources"]}
                self.assertNotIn("prefix", by_id[name])
                self.assertNotIn("ui", read(front / by_id["shell"]["file"]))
                self.assertIn("ui", read(front / by_id[name]["file"]))
