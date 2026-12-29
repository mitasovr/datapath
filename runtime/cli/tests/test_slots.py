"""Slot metadata across catalog resolution, application validation and compilation."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

RUNTIME = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RUNTIME), str(RUNTIME / "cli"), str(RUNTIME / "data/scripts")]
from compile_resources import compile_application
from contracts.resource_graph import resolve_graph
from contracts.slots import ApplicationSlots
from validation import Report, validate_resource


class SlotTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.catalog = self.root / "catalog"
        self.store = self.root / "store"
        self.output = self.root / "compiled"

    def package(self, key, dependencies=(), **slots):
        source = self.catalog / key
        source.mkdir(parents=True, exist_ok=True)
        link = self.store / key / "1.0.0"
        if not link.exists():
            link.parent.mkdir(parents=True)
            link.symlink_to(source)
        index = {"id": key, "manifestVersion": 1, "version": "1.0.0",
                 "dependencies": dict.fromkeys(dependencies, "1.0.0")}
        if slots:
            index["ui"] = {"script": "app.js", "slots": slots}
            (source / "app.js").write_text("opaque source")
        (source / "index.json").write_text(json.dumps(index))
        return source

    def cli(self, *args):
        return subprocess.run([sys.executable, RUNTIME / "cli/datapath.py", *args],
                              capture_output=True, text=True, check=True).stdout

    def compile(self):
        compile_application(self.catalog / "app", self.output, "app", "test", self.store)
        front = self.output / "frontend"
        pointer = json.loads((front / "revision.json").read_text())
        return json.loads((front / pointer["index"]).read_text())

    def test_validate_reachable_declarations_without_opening_assets(self):
        self.package("app", ["child"])
        child = self.package("child")
        manifest = child / "index.json"
        index = json.loads(manifest.read_text())
        for slots in (None, [], "name", {"host": ["x"]}, {"hosts": "x"}, {"provides": None},
                      {"hosts": [False]}, {"hosts": ["\ufeff"]}, {"hosts": [""]}, {"provides": [" \t"]},
                      {"hosts": ["x", "x"]}, {"provides": ["x", "x"]}):
            index["ui"] = {"script": "missing.js", "slots": slots}
            manifest.write_text(json.dumps(index))
            with self.subTest(slots=slots), self.assertRaisesRegex(ValueError, "app -> child.*ui.slots"):
                resolve_graph(self.catalog, "app")
        index["ui"] = {"slots": {"hosts": ["x"]}}
        manifest.write_text(json.dumps(index))
        with self.assertRaisesRegex(ValueError, "script"):
            resolve_graph(self.catalog, "app")
        index["ui"]["script"] = "missing.js"
        manifest.write_text(json.dumps(index))
        self.assertEqual(resolve_graph(self.catalog, "app")["slotRegistry"]["x"]["providers"], [])

    def test_siblings_diamond_and_unfilled_host_in_snapshot_without_grants(self):
        self.package("app", ["shop", "other"])
        self.package("shop", ["shared"], hosts=["product.actions", "empty", "header"])
        self.package("other", ["shared"], hosts=["product.actions"], provides=["header"])
        self.package("shared", provides=["product.actions", "header"])
        self.package("unreachable", provides=["bad", "bad"])
        self.package("unused", provides=["empty"])
        # The shop can receive header contributions from a sibling and a shared dependency.
        graph = resolve_graph(self.catalog, "app")
        self.assertFalse(graph.get("warnings"))
        self.assertCountEqual(graph["slotRegistry"]["header"]["providers"], ["other", "shared"])
        self.assertCountEqual(graph["slotRegistry"]["product.actions"]["hosts"], ["shop", "other"])
        self.assertEqual(graph["slotRegistry"]["product.actions"]["providers"], ["shared"])
        self.assertEqual(graph["slotRegistry"]["empty"], {"hosts": ["shop"], "providers": []})
        self.assertEqual(set(graph["slotRegistry"]), {"product.actions", "empty", "header"})
        index = self.compile()
        self.assertEqual(index["slotRegistry"], graph["slotRegistry"])
        for entry in index["resources"]:
            resource = json.loads((self.output / "frontend" / entry["file"]).read_text())
            self.assertNotIn("workerQueryFields", resource)
            self.assertNotIn("workerFormTypes", resource)
            if entry["id"] != "app":
                self.assertEqual(resource["ui"], {"source": "opaque source"})
        self.package("app", ["shop", "alternate"])
        self.package("shop", hosts=["product.actions"])
        self.package("alternate", provides=["product.actions"])
        self.assertEqual(self.compile()["slotRegistry"],
                         {"product.actions": {"hosts": ["shop"], "providers": ["alternate"]}})
        self.package("app", ["shop"])
        self.assertFalse(resolve_graph(self.catalog, "app").get("warnings"))
        self.assertEqual(self.compile()["slotRegistry"]["product.actions"]["providers"], [])
        self.package("app")
        self.assertNotIn("slotRegistry", self.compile())

    def test_unmatched_name_once_with_all_paths_and_a_suggestion_in_both_clis(self):
        app = self.package("app", ["left", "right"], hosts=["header.right"])
        left = self.package("left", ["shared"], provides=["header.rigth"])
        self.package("right", ["shared"])
        self.package("shared", provides=["header.rigth"])
        self.package("unused", hosts=["header.rigth"])
        report = Report(left)
        validate_resource(left, report, root_launch=True)
        self.assertEqual(report.diagnostics, [])
        command = ("resources", "resolve", "--root", "app", "--catalog", self.catalog)
        graph = json.loads(self.cli(*command, "--json"))
        self.assertEqual(graph["slotRegistry"]["header.rigth"]["hosts"], [])
        self.assertEqual(graph["slotRegistry"]["header.right"]["providers"], [])
        warning, = graph["warnings"]
        self.assertEqual(warning["code"], "DP108")
        self.assertIn(warning["message"], self.cli(*command))
        result = json.loads(self.cli("validate", "--resource", app, "--resource-store", self.store, "--json"))
        self.assertTrue(result["valid"])
        item, = result["diagnostics"]
        self.assertEqual(item["severity"], "warning")
        self.assertEqual(item["message"], warning["message"])
        for detail in ("app -> left", "app -> left -> shared", "header.rigth", "header.right"):
            self.assertIn(detail, item["message"])

    def test_package_does_not_repeat_a_declaration_error(self):
        source = self.package("app", provides=["bad", "bad"])
        report = Report(source)
        validate_resource(source, report, root_launch=True)
        self.assertEqual(report.errors, 1)
        self.assertIn("ui.slots.provides", report.diagnostics[0].message)

    def test_many_shared_slots_do_not_expand_into_all_pairs_of_owners(self):
        owners = [f"owner{i}" for i in range(60)]
        manifests = {"app": {"dependencies": dict.fromkeys(owners, "1.0.0")}}
        for owner in owners:
            manifests[owner] = {"ui": {"slots": {"hosts": ["shared"], "provides": ["shared"]}}}
        warnings = list(ApplicationSlots("app", manifests).warnings())
        self.assertLessEqual(len(warnings), len(owners) * 2)
        for owner in owners:
            self.assertTrue(any(f"{owner} -['shared']-> {owner}" in w["message"] for w in warnings))

    def test_many_unmatched_names_keep_individual_diagnostics_and_typo_hints(self):
        hosts = [f"header.{i}.right" for i in range(100)]
        provides = [name.replace("right", "rigth") for name in hosts]
        slots = {"hosts": hosts, "provides": provides}
        warnings = list(ApplicationSlots("app", {"app": {"ui": {"slots": slots}}}).warnings())
        self.assertEqual(len(warnings), len(provides))
        for name, warning in zip(hosts, warnings):
            self.assertIn(repr(name), warning["message"])

    def test_self_match_does_not_hide_an_indirect_cycle_using_the_same_slot(self):
        for names in (["x", "y"], ["y", "x"]):
            self.package("app", ["b"], hosts=names, provides=["x"])
            self.package("b", hosts=["x"], provides=["y"])
            warnings = resolve_graph(self.catalog, "app")["warnings"]
            messages = [item["message"] for item in warnings]
            self.assertTrue(any("app -['x']-> app" in m for m in messages))
            self.assertTrue(any("app -['y']-> b -['x']-> app" in m for m in messages))

    def test_shared_provider_can_reach_another_provider_of_the_same_name(self):
        self.package("app", ["a", "b"], hosts=["x"])
        self.package("a", hosts=["x"], provides=["x", "y"])
        self.package("b", hosts=["y"], provides=["x"])
        warnings = resolve_graph(self.catalog, "app")["warnings"]
        self.assertTrue(any("a -['x']-> b -['y']-> a" in w["message"] for w in warnings))

    def test_self_and_indirect_slot_cycles_warn_but_dependency_cycle_fails(self):
        app = self.package("app", ["a", "b"], hosts=["solo"], provides=["solo"])
        self.package("a", hosts=["first"], provides=["second"])
        self.package("b", hosts=["second"], provides=["first"])
        result = json.loads(self.cli("validate", "--resource", app, "--resource-store", self.store, "--json"))
        self.assertTrue(result["valid"])
        self.assertEqual(result["summary"]["warnings"], 2)
        self.assertEqual([item["code"] for item in result["diagnostics"]], ["DP109", "DP109"])
        messages = [item["message"] for item in resolve_graph(self.catalog, "app")["warnings"]]
        self.assertCountEqual(messages, [item["message"] for item in result["diagnostics"]])
        self.assertRegex("\n".join(messages), r"app.*solo.*app")
        self.assertRegex("\n".join(messages), r"a\b.*first.*b\b.*second.*a\b|b\b.*second.*a\b.*first.*b\b")
        self.package("b", provides=["first"])
        self.package("a", hosts=["first"])
        self.package("app", ["a", "b"])
        self.assertFalse(resolve_graph(self.catalog, "app").get("warnings"))
        self.package("b", ["app"], provides=["first"])
        with self.assertRaisesRegex(ValueError, "Dependency cycle"):
            self.compile()
