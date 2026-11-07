import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))

from project_binding import ProjectBinding
from source_watcher import compile_snapshot, project_fingerprint
sys.path.insert(0, str(CLI.parents[0] / "data/scripts"))
from compile_resources import compile_project


class SourceWatcherTest(unittest.TestCase):
    def compiled_project(self, root):
        project = self.create_project(root)
        resource = project / "resources/main"
        index = json.loads((resource / "index.json").read_text())
        index["hasura"] = "hasura/subgraph.json"
        self.write_json(resource / "index.json", index)
        self.write_json(resource / "hasura/subgraph.json", {"name": "main", "graphql": {"scope": "main"}, "objects": []})
        compile_project(project, root / "state/compiled")
        return project

    def test_ui_only_change_publishes_atomically_without_runtime_promotion(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.compiled_project(root)
            frontend = root / "state/compiled/frontend"
            old = json.loads((frontend / "revision.json").read_text())
            ui = project / "resources/main/ui/main.json"
            self.write_json(ui, {"root": "main", "elements": {"main": {"type": "Card", "props": {"title": "New title"}, "children": []}}})
            with patch("source_watcher.git_revision", return_value=None), patch("source_watcher.subprocess.run") as run:
                result = compile_snapshot(root / "state", "test", project, root / "manage.py")
                run.assert_not_called()
            self.assertEqual(result["status"], "ready")
            self.assertEqual(result["mode"], "frontend-only")
            new = json.loads((frontend / "revision.json").read_text())
            self.assertNotEqual(new["revision"], old["revision"])
            for pointer in [old, new]:
                index = json.loads((frontend / pointer["index"]).read_text())
                resource = json.loads((frontend / index["resources"][0]["file"]).read_text())
                title = resource["interface"]["elements"]["main"]["props"].get("title")
                self.assertEqual(title, "New title" if pointer == new else None)
            ui.write_text("{")
            invalid = compile_snapshot(root / "state", "test", project, root / "manage.py")
            self.assertEqual(invalid["status"], "invalid")
            self.assertEqual(json.loads((frontend / "revision.json").read_text()), new)

    def test_backend_change_still_requires_promotion(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.compiled_project(root)
            self.write_json(project / "resources/main/hasura/subgraph.json", {"name": "main", "graphql": {"scope": "changed"}, "objects": []})
            with patch("source_watcher.git_revision", return_value=None), patch("source_watcher.subprocess.run") as run:
                run.return_value.returncode = 0
                compile_snapshot(root / "state", "test", project, root / "manage.py")
                self.assertIn("promote", run.call_args.args[0])

    def test_graphql_document_change_keeps_runtime_query_validation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.compiled_project(root)
            resource = project / "resources/main"
            index = json.loads((resource / "index.json").read_text())
            index["queries"] = [{"id": "new_query", "file": "graphql/new.graphql"}]
            self.write_json(resource / "index.json", index)
            (resource / "graphql").mkdir()
            (resource / "graphql/new.graphql").write_text("query New { unavailable_field }")
            with patch("source_watcher.git_revision", return_value=None), patch("source_watcher.subprocess.run") as run:
                run.return_value.returncode = 0
                compile_snapshot(root / "state", "test", project, root / "manage.py")
                self.assertTrue(run.called, "GraphQL changes must retain live candidate validation")
                self.assertIn("promote", run.call_args.args[0])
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
