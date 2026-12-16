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

    def test_every_example_uses_direct_assets(self):
        project = ROOT / "examples/ui-vega/.datapath"
        for binding in json.loads((project/"project.json").read_text())["resources"]:
            resource = project / binding["path"]
            index = json.loads((resource / "index.json").read_text())
            self.assertFalse({"interfaces", "entrypoint"} & index.keys())
            spec = index["ui"]
            self.assertTrue((resource / spec["script"]).is_file())
            if binding["prefix"] == "personal-budget":
                self.assertIn("/uploader", (resource / spec["script"]).read_text())
