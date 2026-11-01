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

    def test_runtime_status_accepts_json_without_invoking_a_mutating_command(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(datapath.subprocess, "run") as run:
                run.return_value.returncode = 0
                self.invoke(
                    "status", "--json", "--instance", "test",
                    data_home=root / "state",
                )

            command = run.call_args.args[0]
            self.assertIn("status", command)
            self.assertIn("--json", command)
            self.assertNotIn("start", command)
            self.assertNotIn("restart", command)
            self.assertNotIn("stop", command)

    def test_runtime_status_discovers_the_only_running_instance(self):
        compose = unittest.mock.MagicMock()
        compose.returncode = 0
        compose.stdout = json.dumps([
            {
                "Name": "datapath-datapath-planning",
                "Status": "running(6)",
            }
        ])

        with patch.object(datapath.subprocess, "run", return_value=compose):
            instance = datapath.discover_running_instance()

        self.assertEqual(instance, "datapath-planning")

    def test_runtime_status_does_not_guess_between_multiple_running_instances(self):
        compose = unittest.mock.MagicMock()
        compose.returncode = 0
        compose.stdout = json.dumps([
            {"Name": "datapath-alpha", "Status": "running(6)"},
            {"Name": "datapath-beta", "Status": "running(6)"},
        ])

        with patch.object(datapath.subprocess, "run", return_value=compose):
            instance = datapath.discover_running_instance()

        self.assertIsNone(instance)

    def test_restart_discovers_and_reuses_the_only_running_instance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.create_project(root)
            with patch.object(
                datapath,
                "discover_running_instances",
                return_value=["datapath-planning"],
            ), patch.object(datapath, "run_checked") as run_checked, patch.object(
                datapath, "stop_source_watcher"
            ) as stop_watcher, patch.object(
                datapath, "start_source_watcher"
            ) as start_watcher, patch.object(
                datapath, "development_checkout", return_value=False
            ):
                self.invoke(
                    "restart", "--project", str(project), data_home=root / "state"
                )

            stop_watcher.assert_called_once_with(
                root / "state/instances/datapath-planning", "datapath-planning"
            )
            start_watcher.assert_called_once()
            command = run_checked.call_args.args[0]
            self.assertEqual(command[command.index("--instance") + 1], "datapath-planning")
            self.assertEqual(
                command[command.index("--state") + 1],
                str(root / "state/instances/datapath-planning"),
            )

    def test_restart_keeps_an_explicit_instance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.create_project(root)
            with patch.object(
                datapath, "discover_running_instances"
            ) as discover, patch.object(
                datapath, "run_checked"
            ) as run_checked, patch.object(
                datapath, "stop_source_watcher"
            ), patch.object(
                datapath, "start_source_watcher"
            ), patch.object(
                datapath, "development_checkout", return_value=False
            ):
                self.invoke(
                    "restart", "--project", str(project),
                    "--instance", "chosen", data_home=root / "state",
                )

            discover.assert_not_called()
            command = run_checked.call_args.args[0]
            self.assertEqual(command[command.index("--instance") + 1], "chosen")

    def test_restart_refuses_ambiguous_or_unavailable_instance_discovery(self):
        cases = [
            (["alpha", "beta"], "Multiple running Datapath instances"),
            ([], "No running Datapath instance"),
            (None, "Cannot discover running Datapath instances"),
        ]
        for discovered, message in cases:
            with self.subTest(discovered=discovered), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                project = self.create_project(root)
                with patch.object(
                    datapath, "discover_running_instances", return_value=discovered
                ), patch.object(datapath, "run_checked") as run_checked, patch.object(
                    datapath, "stop_source_watcher"
                ) as stop_watcher:
                    with self.assertRaisesRegex(SystemExit, message):
                        self.invoke(
                            "restart", "--project", str(project),
                            data_home=root / "state",
                        )

                run_checked.assert_not_called()
                stop_watcher.assert_not_called()

    def test_init_creates_a_valid_project(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            destination = root / "new-project"
            self.invoke("init", str(destination), data_home=root / "state")
            report = datapath.validate_project(destination / ".datapath")
            self.assertEqual(report.errors, 0)

    def test_agent_skill_project_install_status_and_uninstall(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self.invoke(
                "agent", "install", "all", "--scope", "project",
                "--project", str(root), "--yes", data_home=root / "state",
            )
            self.assertIn("Installed datapath-runtime for codex using copy", output)
            self.assertTrue((root / ".agents/skills/datapath-runtime/SKILL.md").is_file())
            self.assertTrue((root / ".claude/skills/datapath-runtime/SKILL.md").is_file())
            self.assertTrue((root / ".cursor/skills/datapath-runtime/SKILL.md").is_file())

            output = self.invoke(
                "agent", "status", "all", "--scope", "project",
                "--project", str(root), "--json", data_home=root / "state",
            )
            self.assertTrue(all(item["managed"] for item in json.loads(output)["agents"]))

            self.invoke(
                "agent", "uninstall", "all", "--scope", "project",
                "--project", str(root), "--yes", data_home=root / "state",
            )
            self.assertFalse((root / ".agents/skills/datapath-runtime").exists())
            self.assertFalse((root / ".claude/skills/datapath-runtime").exists())
            self.assertFalse((root / ".cursor/skills/datapath-runtime").exists())

    def test_agent_skill_refuses_to_replace_unmanaged_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / ".agents/skills/datapath-runtime"
            target.mkdir(parents=True)
            (target / "SKILL.md").write_text("user-owned")
            with self.assertRaisesRegex(RuntimeError, "unmanaged skill"):
                self.invoke(
                    "agent", "install", "codex", "--scope", "project",
                    "--project", str(root), "--yes", data_home=root / "state",
                )
            self.assertEqual((target / "SKILL.md").read_text(), "user-owned")

    def test_codex_desktop_is_detected_without_cli_in_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            home = root / "home"
            applications = root / "Applications"
            (home / ".codex").mkdir(parents=True)
            (applications / "ChatGPT.app").mkdir(parents=True)
            with patch.object(datapath.shutil, "which", return_value=None), \
                    patch.object(datapath.platform, "system", return_value="Darwin"):
                detection = datapath.agent_detection("codex", home, applications)

            self.assertTrue(detection["detected"])
            self.assertFalse(detection["cliAvailable"])
            self.assertIn(f"home:{home / '.codex'}", detection["evidence"])
            self.assertIn(f"app:{applications / 'ChatGPT.app'}", detection["evidence"])

    def test_agent_install_accepts_the_default_confirmation(self):
        statuses = [{"agent": "codex", "scope": "user", "path": "/tmp/skill"}]
        with patch.object(datapath.sys.stdin, "isatty", return_value=True), \
                patch("builtins.input", return_value=""):
            self.assertTrue(datapath.confirm_agent_changes("install", statuses, False))

    def test_agent_cancellation_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = io.StringIO()
            with patch.object(sys, "argv", [
                    "datapath", "agent", "install", "codex", "--scope", "project",
                    "--project", str(root),
                ]), patch.object(datapath, "data_home", return_value=root / "state"), \
                    patch.object(datapath.sys.stdin, "isatty", return_value=True), \
                    patch("builtins.input", return_value="n"), \
                    contextlib.redirect_stdout(output):
                datapath.main()

            self.assertIn("Cancelled.", output.getvalue())
            self.assertFalse((root / ".agents/skills/datapath-runtime").exists())


if __name__ == "__main__":
    unittest.main()
