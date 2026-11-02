import json
from pathlib import Path
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))

from project_resources import ProjectResources


class ProjectResourcesTest(unittest.TestCase):
    def write_json(self, path: Path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def create_resource(self, path: Path, resource_id: str):
        self.write_json(path / "index.json", {
            "version": 1,
            "id": resource_id,
            "entrypoint": {"interface": "main"},
            "interfaces": [{"id": "main", "file": "ui/main.json"}],
            "queries": [],
            "visualizations": [],
        })
        self.write_json(path / "ui/main.json", {
            "root": "main",
            "elements": {"main": {"type": "Main", "props": {}, "children": []}},
        })

    def create_project(self, root: Path) -> Path:
        project = root / ".datapath"
        self.create_resource(project / "resources/main", "main")
        self.write_json(project / "project.json", {
            "version": 1,
            "id": "resources-test",
            "defaultResource": "main",
            "resources": [{"path": "resources/main", "prefix": "main"}],
        })
        return project

    def test_local_resource_is_stored_relative_to_the_project(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            self.create_resource(project / "resources/reports", "reports")

            ProjectResources(project).add(project / "resources/reports", "reports")

            manifest = json.loads((project / "project.json").read_text())
            self.assertEqual(manifest["resources"][1]["path"], "resources/reports")

    def test_invalid_or_conflicting_add_is_byte_for_byte_atomic(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.create_project(root)
            invalid = root / "invalid"
            self.write_json(invalid / "index.json", {"version": 1, "id": "invalid"})
            manifest_path = project / "project.json"
            original = manifest_path.read_bytes()

            with self.assertRaisesRegex(RuntimeError, "invalid"):
                ProjectResources(project).add(invalid, "other")
            self.assertEqual(manifest_path.read_bytes(), original)

            valid = root / "valid"
            self.create_resource(valid, "valid")
            with self.assertRaisesRegex(RuntimeError, "prefix"):
                ProjectResources(project).add(valid, "main/details")
            self.assertEqual(manifest_path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
