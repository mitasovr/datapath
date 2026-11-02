import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest


CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))

from project_binding import ProjectBinding
from source_watcher import compile_snapshot, project_fingerprint


class SourceWatcherTest(unittest.TestCase):
    def write_json(self, path: Path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def create_project(self, root: Path) -> Path:
        project = root / ".datapath"
        self.write_json(project / "project.json", {
            "version": 1,
            "id": "watched-project",
            "defaultResource": "main",
            "resources": [{"path": "resources/main", "prefix": "main"}],
        })
        self.write_json(project / "resources/main/index.json", {
            "version": 1,
            "id": "main",
            "entrypoint": {"interface": "main"},
            "interfaces": [{"id": "main", "file": "ui/main.json"}],
            "queries": [],
            "visualizations": [],
        })
        self.write_json(project / "resources/main/ui/main.json", {
            "root": "main",
            "elements": {"main": {"type": "Main", "props": {}, "children": []}},
        })
        return project

    def test_fingerprint_changes_with_file_content(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            before = project_fingerprint(project)
            (project / "resources/main/ui/main.json").write_text("changed")
            self.assertNotEqual(before, project_fingerprint(project))

    def test_fingerprint_includes_external_resource_directories(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.create_project(root / "project")
            external = root / "external-resource"
            self.write_json(external / "index.json", {
                "version": 1,
                "id": "external",
                "entrypoint": {"interface": "main"},
                "interfaces": [{"id": "main", "file": "ui/main.json"}],
                "queries": [],
                "visualizations": [],
            })
            self.write_json(external / "ui/main.json", {
                "root": "main",
                "elements": {"main": {"type": "Main", "props": {}, "children": []}},
            })
            manifest = json.loads((project / "project.json").read_text())
            manifest["resources"].append({
                "path": str(external.resolve()),
                "prefix": "external",
            })
            self.write_json(project / "project.json", manifest)

            before = project_fingerprint(project)
            (external / "ui/main.json").write_text("changed")

            self.assertNotEqual(before, project_fingerprint(project))

    def test_invalid_change_retains_previous_success_status(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state = root / "state"
            project = self.create_project(root)
            manage = root / "manage.py"
            manage.write_text("raise SystemExit(0)\n")
            ready = compile_snapshot(state, "test", project, manage)
            self.assertEqual(ready["status"], "ready")
            (project / "project.json").write_text("{")
            invalid = compile_snapshot(state, "test", project, manage)
            self.assertEqual(invalid["status"], "invalid")
            self.assertEqual(invalid["lastSuccessAt"], ready["lastSuccessAt"])

    def test_background_watcher_compiles_after_a_debounced_change(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state = root / "state"
            project = self.create_project(root)
            ProjectBinding(state).bind(project, watch=True)
            manage = root / "manage.py"
            manage.write_text("raise SystemExit(0)\n")
            process = subprocess.Popen([
                sys.executable,
                str(CLI / "source_watcher.py"),
                "--state", str(state),
                "--instance", "test",
                "--manage", str(manage),
            ])
            try:
                deadline = time.monotonic() + 3
                while not (state / "source-watcher.pid").exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue((state / "source-watcher.pid").exists())
                ui = project / "resources/main/ui/main.json"
                ui.write_text(ui.read_text() + "\n")
                status = state / "diagnostics/source-watcher.json"
                deadline = time.monotonic() + 15
                value = None
                while time.monotonic() < deadline:
                    if status.exists():
                        value = json.loads(status.read_text())
                        if value.get("status") == "ready":
                            break
                    time.sleep(0.1)
                self.assertIsNotNone(value)
                self.assertEqual(value["status"], "ready")
            finally:
                process.terminate()
                process.wait(timeout=3)


if __name__ == "__main__":
    unittest.main()
