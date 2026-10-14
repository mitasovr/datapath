import json
from pathlib import Path
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))

from validation import validate_project


class ValidationTest(unittest.TestCase):
    def write_json(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def create_project(self, root):
        project = root / ".datapath"
        self.write_json(project / "project.json", {
            "version": 1,
            "id": "test-project",
            "resources": [{"path": "resources/main"}],
        })
        resource = project / "resources/main"
        self.write_json(resource / "index.json", {
            "version": 1,
            "id": "main",
            "entrypoint": {"interface": "main"},
            "interfaces": [{"id": "main", "file": "ui/main.json"}],
            "queries": [],
            "visualizations": [],
        })
        self.write_json(resource / "ui/main.json", {
            "root": "main",
            "elements": {
                "main": {"type": "Main", "props": {}, "children": []},
            },
        })
        return project

    def test_accepts_minimal_project(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = validate_project(self.create_project(Path(temporary)))
            self.assertEqual(report.errors, 0, report.diagnostics)

    def test_reports_broken_ui_reference_with_stable_code(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.create_project(Path(temporary))
            ui = project / "resources/main/ui/main.json"
            value = json.loads(ui.read_text())
            value["elements"]["main"]["children"] = ["missing"]
            ui.write_text(json.dumps(value))

            report = validate_project(project)

            self.assertIn("DP024", [item.code for item in report.diagnostics])


if __name__ == "__main__":
    unittest.main()
