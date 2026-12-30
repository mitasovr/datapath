"""Compile the four shop variants prepared by the resource author guide."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

RUNTIME = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RUNTIME / "data/scripts"))
from compile_resources import compile_application

EXAMPLE = RUNTIME.parent / "examples/slots"
RESOURCES = EXAMPLE / ".datapath/resources"


def read(path):
    return json.loads(path.read_text())


class SlotExampleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve()
        self.packages = self.directory / "packages"
        self.prepare = [sys.executable, str(EXAMPLE / "prepare.py"), str(self.packages)]

    def test_only_the_requested_providers_are_reachable_with_the_same_shop_ui(self):
        subprocess.run(self.prepare, check=True)
        shop = RESOURCES / "shop"
        original = read(shop / "index.json")
        for variant, peers in (("none", []), ("basket", ["basket"]), ("offers", ["offers"]),
                               ("both", ["basket", "offers"])):
            with self.subTest(variant=variant):
                root = self.packages / variant
                manifest = read(root / "index.json")
                self.assertEqual(manifest, {**original, "dependencies": {
                    name: original["dependencies"][name] for name in peers
                }})
                out = self.directory / "compiled" / variant
                compile_application(root, out, "shop", "slot_example", self.packages / "store")
                front = out / "frontend"
                index = read(front / "index.json")
                self.assertEqual(index["defaultResource"], "shop")
                self.assertCountEqual(index["applicationIds"], ["shop", *peers])
                self.assertFalse(index.get("graphqlResources"))
                self.assertCountEqual(index["slotRegistry"]["product.actions"]["providers"], peers)
                self.assertEqual(index["slotRegistry"]["header.right"]["providers"],
                                 ["basket"] if "basket" in peers else [])
                self.assertCountEqual([row["id"] for row in index["resources"]], ["shop", *peers])
                for row in index["resources"]:
                    if row["id"] == "shop":
                        self.assertEqual(row["prefix"], "")
                    else:
                        self.assertNotIn("prefix", row)
                    self.assertEqual(row["isDefault"], row["id"] == "shop")
                    package = read(front / row["file"])
                    self.assertFalse(package.get("workerQueryFields"))
                    self.assertFalse(package.get("workerFormTypes"))
                    source = RESOURCES / row["id"]
                    ui = read(source / "index.json")["ui"]
                    for key, field in (("script", "source"), ("styles", "styles")):
                        self.assertEqual(package["ui"][field].encode(), (source / ui[key]).read_bytes())

    def test_preparing_again_does_not_overwrite_author_edits(self):
        subprocess.run(self.prepare, check=True)
        edited = self.packages / "none/index.json"
        edited.write_text("local edits")
        result = subprocess.run(self.prepare, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("already exists", result.stderr)
        self.assertEqual(edited.read_text(), "local edits")

    def test_refuses_unsafe_pins_and_destinations_before_copying(self):
        fixture = self.directory / "examples/slots"
        shutil.copytree(EXAMPLE, fixture)
        (self.directory / "runtime").symlink_to(RUNTIME, target_is_directory=True)
        resources = fixture / ".datapath/resources"
        manifest = resources / "shop/index.json"
        config = read(manifest)
        for invalid in ("nested", "pin"):
            with self.subTest(invalid=invalid):
                destination = resources / "generated" if invalid == "nested" else self.packages
                if invalid == "pin":
                    config["dependencies"]["basket"] = "../../../escaped"
                    manifest.write_text(json.dumps(config))
                result = subprocess.run([sys.executable, str(fixture / "prepare.py"), destination],
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                diagnostic = "outside the resource directory" if invalid == "nested" else "exact SemVer"
                self.assertIn(diagnostic, result.stderr)
                self.assertFalse(destination.exists())
                self.assertFalse((self.directory / "escaped").exists())
