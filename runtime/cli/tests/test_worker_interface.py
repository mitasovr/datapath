import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
CLI = ROOT / "runtime/cli/datapath.py"
COMPILER = ROOT / "runtime/data/scripts/compile_resources.py"


class WorkerInterfaceTest(unittest.TestCase):
    def test_init_builds_a_self_contained_project(self):
        with tempfile.TemporaryDirectory() as work:
            subprocess.run([sys.executable, CLI, "init", work], check=True)
            project = Path(work) / ".datapath"
            ui = project / "resources/main/index.json"
            index = json.loads(ui.read_text())
            self.assertFalse(list((ui.parent / "ui").glob("*.json")))
            spec = index["ui"]
            self.assertEqual(spec, {"script":"ui/bundle.js", "styles":"ui/bundle.css"})
            for key in ("entrypoint", "interfaces"):
                ui.write_text(json.dumps({**index, key: []}))
                self.check_project(project, work, False)
            self.assertEqual(set(spec), {"script", "styles"})
            for file in spec.values():
                self.assertTrue((ui.parent / file).read_bytes())
            for invalid in [{"root":"a","elements":{}}, {"script":"/tmp/x.js"},
                            {"script":"../../../outside.js"}, {"script":"missing.js"},
                            {"script":spec["script"], "elements":{}}]:
                ui.write_text(json.dumps({**index, "ui":invalid}))
                self.check_project(project, work, False)
            ui.write_text(json.dumps(index))
            self.check_project(project, work, True)

    def check_project(self, project, work, valid):
        for command in [[CLI, "validate", "--project", project],
                        [COMPILER, "--project", project, "--output", Path(work)/"out"]]:
            result = subprocess.run([sys.executable,*command], capture_output=True, text=True)
            self.assertEqual(result.returncode == 0, valid, (result.stdout,result.stderr))

    def test_project_validator_and_compiler_require_registered_exact_dependencies(self):
        with tempfile.TemporaryDirectory() as work:
            subprocess.run([sys.executable, CLI, "init", work], check=True)
            project = Path(work) / ".datapath"
            path = project / "resources/main/index.json"
            original = json.loads(path.read_text())
            versioned = {**original, "version": "1.2.3", "dependencies": {"peer": "2.0.0"}}
            path.write_text(json.dumps(versioned))
            peer = Path(work) / "external"
            peer.mkdir()
            (peer / "app.js").write_text("run()")
            provider = {**original, "id": "peer", "version": "2.0.0", "ui": {"script": "app.js"}}
            index = peer / "index.json"
            index.write_text(json.dumps(provider))
            self.check_project(project, work, False)
            manifest = project / "project.json"
            bindings = json.loads(manifest.read_text())
            bindings["resources"].insert(0, {"path": str(peer), "prefix": "custom"})
            manifest.write_text(json.dumps(bindings))
            self.check_project(project, work, True)
            previous = (Path(work) / "out/resources.json").read_bytes()
            for changes in ({"version": "2.0.0+build"}, {"dependencies": {"missing": "1.0.0"}},
                            {"dependencies": {"main": "1.2.3"}}):
                index.write_text(json.dumps({**provider, **changes}))
                self.check_project(project, work, False)
                self.assertEqual((Path(work) / "out/resources.json").read_bytes(), previous)
            index.write_text(json.dumps(provider))
            path.write_text(json.dumps(versioned).replace('"peer":', '"peer":"3.0.0","peer":'))
            self.check_project(project, work, False)
            for changes in ({"version": None}, {"dependencies": {"peer": "2.x"}}):
                path.write_text(json.dumps({**versioned, **changes}))
                self.check_project(project, work, False)
            self.assertEqual(original["manifestVersion"], 1)
            self.assertEqual(original["version"], "0.1.0")
            self.assertEqual(json.loads((project / "project.json").read_text())["version"], 1)
            for bad in (
                {**original, "version": 1},
                {**original, "manifestVersion": True},
                {**original, "resourceVersion": "1.2.3"},
                {k: v for k, v in original.items() if k != "version"},
                {k: v for k, v in original.items() if k != "manifestVersion"},
            ):
                path.write_text(json.dumps(bad))
                self.check_project(project, work, False)

    def test_release_package_requires_manifest_format_and_exact_version(self):
        from runtime.cli.resource_package import Problem, files_for
        release = {"id": "tool", "ui": {"script": "ui/app.js"}, "queries": []}
        current = {**release, "manifestVersion": 1, "version": "1.2.3"}
        self.assertEqual(files_for(current), {"index.json", "ui/app.js"})
        for bad in ({**release, "version": 1}, {**release, "manifestVersion": 1},
                    {**current, "version": "1.x"}, {**current, "resourceVersion": "1.2.3"}):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                files_for(bad)

    def test_every_example_uses_direct_assets(self):
        project = ROOT / "examples/basic/.datapath"
        for binding in json.loads((project/"project.json").read_text())["resources"]:
            resource = project / binding["path"]
            index = json.loads((resource / "index.json").read_text())
            self.assertFalse({"interfaces", "entrypoint"} & index.keys())
            spec = index["ui"]
            self.assertTrue((resource / spec["script"]).is_file())
            if binding["prefix"] == "personal-budget":
                self.assertIn("/uploader", (resource / spec["script"]).read_text())
