import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))

import datapath


class DatapathCliTest(unittest.TestCase):
    def write_json(self, path: Path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def create_project(self, root: Path) -> Path:
        project = root / "project" / ".datapath"
        self.write_json(project / "project.json", {
            "version": 1,
            "id": "cli-project",
            "resources": [{"path": "resources/main"}],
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

    def invoke(self, *arguments, data_home: Path):
        output = io.StringIO()
        with patch.object(sys, "argv", ["datapath", *arguments]), \
                patch.object(datapath, "data_home", return_value=data_home), \
                contextlib.redirect_stdout(output):
            datapath.main()
        return output.getvalue()

    def test_source_commands_round_trip(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.create_project(root)
            output = self.invoke(
                "source", "add", str(project.parent), "--watch", data_home=root / "state"
            )
            self.assertIn("Registered source cli-project", output)
            output = self.invoke("source", "list", "--json", data_home=root / "state")
            payload = json.loads(output)
            self.assertEqual(payload["sources"][0]["id"], "cli-project")
            self.assertTrue(payload["sources"][0]["watch"])
            output = self.invoke("source", "status", "cli-project", data_home=root / "state")
            self.assertIn("cli-project: valid", output)
            output = self.invoke("source", "remove", "cli-project", data_home=root / "state")
            self.assertIn("Removed source cli-project", output)

    def test_validate_json_and_config_get(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.create_project(root)
            output = self.invoke(
                "validate", "--project", str(project), "--json", data_home=root / "state"
            )
            self.assertTrue(json.loads(output)["valid"])
            instance = root / "state/instances/test"
            instance.mkdir(parents=True)
            (instance / "runtime.env").write_text("DATAPATH_GRAPHQL_PORT=4328\n")
            output = self.invoke(
                "config", "get", "port", "--instance", "test", data_home=root / "state"
            )
            self.assertEqual(output.strip(), "4328")

    def test_logs_and_config_set_dispatch_to_runtime_manager(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(datapath, "run_checked") as run_checked:
                self.invoke(
                    "logs", "gateway", "--tail", "25", "--instance", "test",
                    data_home=root,
                )
                command = run_checked.call_args.args[0]
                self.assertIn("logs", command)
                self.assertIn("gateway", command)
                self.assertIn("25", command)

            with patch.object(datapath, "run_checked") as run_checked:
                output = self.invoke(
                    "config", "set", "port", "4329", "--instance", "test",
                    data_home=root,
                )
                command = run_checked.call_args.args[0]
                self.assertIn("config-port", command)
                self.assertIn("4329", command)
                self.assertIn("restart", output)

    def test_init_creates_a_valid_project(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            destination = root / "new-project"
            self.invoke("init", str(destination), data_home=root / "state")
            report = datapath.validate_project(destination / ".datapath")
            self.assertEqual(report.errors, 0)


if __name__ == "__main__":
    unittest.main()
