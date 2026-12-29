import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))

import datapath
from project_binding import ProjectBinding


class DatapathCliTest(unittest.TestCase):
    def write_json(self, path: Path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def create_project(self, root: Path) -> Path:
        project = root / "project" / ".datapath"
        self.write_json(project / "project.json", {
            "version": 1,
            "id": "cli-project",
            "defaultResource": "main",
            "resources": [{"path": "resources/main", "prefix": "main"}],
        })
        self.write_json(project / "resources/main/index.json", {
            "manifestVersion": 1, "version": "0.1.0",
            "id": "main",
            "ui": {"script": "ui/app.js"},
            "queries": [],

        })
        (project / 'resources/main/ui/app.js').parent.mkdir(parents=True, exist_ok=True)
        (project / 'resources/main/ui/app.js').write_text("run()")
        return project

    def invoke(self, *arguments, data_home: Path):
        output = io.StringIO()
        with patch.object(sys, "argv", ["datapath", *arguments]), \
                patch.dict(os.environ, {"DATAPATH_DATA_HOME": str(data_home)}), \
                contextlib.redirect_stdout(output):
            datapath.main()
        return output.getvalue()

    def test_resource_commands_edit_the_project_manifest_without_instance_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.create_project(root)
            external = root / "external"
            self.write_json(external / "index.json", {
                "manifestVersion": 1, "version": "0.1.0",
                "id": "external",
                "ui": {"script": "ui/app.js"},
                "queries": [],

            })
            (external / 'ui/app.js').parent.mkdir(parents=True, exist_ok=True)
            (external / 'ui/app.js').write_text("run()")
            output = self.invoke(
                "resources", "add", str(external), "--prefix", "tools",
                "--project", str(project), "--json", data_home=root / "unused-state"
            )
            self.assertEqual(json.loads(output)["id"], "external")
            output = self.invoke(
                "resources", "list", "--project", str(project), "--json",
                data_home=root / "other-unused-state",
            )
            payload = json.loads(output)
            self.assertEqual(
                [(item["id"], item["prefix"]) for item in payload["resources"]],
                [("main", "main"), ("external", "tools")],
            )
            self.assertEqual(payload["defaultResource"], "main")

            output = self.invoke(
                "resources", "show", "external", "--project", str(project), "--json",
                data_home=root / "unused-state",
            )
            self.assertEqual(json.loads(output)["id"], "external")
            self.invoke(
                "resources", "prefix", "external", "utilities",
                "--project", str(project), data_home=root / "unused-state",
            )
            self.invoke(
                "resources", "default", "external", "--project", str(project),
                data_home=root / "unused-state",
            )
            self.invoke(
                "resources", "remove", "main", "--project", str(project),
                data_home=root / "unused-state",
            )

            manifest = json.loads((project / "project.json").read_text())
            self.assertEqual(manifest["defaultResource"], "external")
            self.assertEqual(
                manifest["resources"],
                [{"path": str(external.resolve()), "prefix": "utilities"}],
            )
            self.assertFalse((root / "unused-state").exists())
            self.assertTrue((project / "resources/main/index.json").exists())

    def test_validate_json_and_config_get(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.create_project(root)
            output = self.invoke(
                "validate", "--project", str(project), "--json", data_home=root / "state"
            )
            self.assertTrue(json.loads(output)["valid"])
            self.compose_state(root)
            output = self.invoke(
                "config", "get", "port", "--instance", "test", data_home=root / "state"
            )
            self.assertEqual(output.strip(), "4328")

    def test_resource_edit_errors_leave_the_manifest_unchanged(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.create_project(root)
            manifest_path = project / "project.json"
            original = manifest_path.read_bytes()

            with self.assertRaisesRegex(RuntimeError, "default resource"):
                self.invoke(
                    "resources", "remove", "main", "--project", str(project),
                    data_home=root / "unused-state",
                )
            self.assertEqual(manifest_path.read_bytes(), original)

            with self.assertRaisesRegex(RuntimeError, "Unknown resource"):
                self.invoke(
                    "resources", "prefix", "missing", "other",
                    "--project", str(project), data_home=root / "unused-state",
                )
            self.assertEqual(manifest_path.read_bytes(), original)

    def test_logs_and_config_set_dispatch_to_runtime_manager(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.compose_state(root)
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
            self.compose_state(root, "test")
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

    def test_runtime_commands_require_a_unique_running_instance_or_explicit_selection(self):
        for command in ["status", "stop", "logs", "config"]:
            with self.subTest(command=command), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                inventory = self.compose_state(root, "alpha")
                self.assertEqual(datapath.instance_state(None, command), root / ".runtime/alpha")
                inventory["beta"] = "running(4)"
                with self.assertRaisesRegex(SystemExit, "Multiple running Datapath instances"):
                    datapath.instance_state(None, command)
                self.assertEqual(datapath.instance_state("alpha", command), root / ".runtime/alpha")
                inventory.clear()
                with self.assertRaisesRegex(SystemExit, "No running Datapath instance"):
                    datapath.instance_state(None, command)
                with self.assertRaisesRegex(SystemExit, "Unknown Datapath instance"):
                    datapath.instance_state("alpha", command)

    def compose_state(self, work, name="test", status="running(4)", port=4328):
        state = work / ".runtime" / name
        self.write_json(state / "instance.json", {
            "instance": name, "resource": "demo", "source": str(work / "source"),
        })
        (state / "runtime.env").write_text(f"DATAPATH_GRAPHQL_PORT={port}\n")
        self.write_json(state / "storage.compose.json", {})
        inventory = datapath.ComposeInstances()
        inventory[name] = status
        inventory.locations[name] = state
        self.enterContext(patch.object(datapath, "discover_compose_instances", return_value=inventory))
        return inventory

    def test_inventory_lists_only_compose_projects_even_with_legacy_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            legacy = root / "instances"
            (legacy / "orphan").mkdir(parents=True)
            (legacy / "orphan/runtime.env").write_text("DATAPATH_GRAPHQL_PORT=4400\n")
            inventory = self.compose_state(root / "first", "running")
            stopped = self.compose_state(root / "second", "stopped", "exited(4)", 4444)
            stopped.update(inventory)
            stopped.locations.update(inventory.locations)
            with patch.object(Path, "iterdir", side_effect=AssertionError("directory scan")):
                payload = json.loads(self.invoke("instances", "list", "--json", data_home=root))
            self.assertTrue(payload["dockerAvailable"])
            self.assertEqual([(i["name"], i["state"], i["port"]) for i in payload["instances"]],
                             [("running", "running", 4328), ("stopped", "stopped", 4444)])

    def test_empty_or_unavailable_compose_never_uses_saved_instances(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            old = root / "instances/saved"
            old.mkdir(parents=True)
            (old / "runtime.env").write_text("DATAPATH_GRAPHQL_PORT=4400\n")
            for inventory in [None, datapath.ComposeInstances()]:
                with self.subTest(inventory=inventory), patch.object(
                    datapath, "discover_compose_instances", return_value=inventory
                ), patch.object(datapath, "run_checked") as dispatch:
                    self.assertEqual(json.loads(self.invoke("instances", "list", "--json", data_home=root)),
                                     {"dockerAvailable": inventory is not None, "instances": []})
                    for args in [("stop",), ("logs",), ("status",), ("config", "get", "port"),
                                 ("connectors", "list"), ("manage", "serve")]:
                        with self.subTest(args=args), patch.dict(os.environ, {"DATAPATH_MANAGEMENT_TOKEN":"test"}), \
                                self.assertRaisesRegex((RuntimeError, SystemExit), "Docker|Unknown Datapath instance"):
                            self.invoke(*args, "--instance", "saved", data_home=root)
                    dispatch.assert_not_called()
            self.assertEqual(list(old.iterdir()), [old / "runtime.env"])

    def test_missing_or_legacy_compose_config_never_supplies_a_port_or_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            old = root / "instances/saved"
            old.mkdir(parents=True)
            (old / "runtime.env").write_text("DATAPATH_GRAPHQL_PORT=4400\n")
            missing = root / "work/.runtime/saved"
            for config in ("", str(old / "storage.compose.json"), str(missing / "storage.compose.json")):
                rows = [{"Name":"datapath-saved", "Status":"exited(1)", "ConfigFiles":config}]
                with self.subTest(config=config), patch.object(datapath.subprocess, "run") as docker, \
                        patch.object(datapath, "run_checked") as dispatch:
                    docker.return_value.returncode = 0
                    docker.return_value.stdout = json.dumps(rows)
                    items = json.loads(self.invoke("instances", "list", "--json", data_home=root))["instances"]
                    self.assertEqual([(i["name"], i["port"]) for i in items], [("saved", None)])
                    with self.assertRaisesRegex(RuntimeError, "configuration"):
                        self.invoke("logs", "--instance", "saved", data_home=root)
                    dispatch.assert_not_called()
                    self.assertFalse(missing.exists())

    def test_connectors_use_the_compose_work_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.compose_state(root / "work")
            with patch("connector_manager.run") as run:
                self.invoke("connectors", "list", "--instance", "test", data_home=root)
                self.assertEqual(run.call_args.args[1], root.resolve() / "work/.runtime-data/demo")

    def test_logs_without_instance_uses_the_only_running_instance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.compose_state(root, "planning")
            with patch.object(datapath, "run_checked") as run_checked:
                self.invoke("logs", "gateway", data_home=root / "state")

            command = run_checked.call_args.args[0]
            self.assertEqual(command[command.index("--instance") + 1], "planning")
            self.assertEqual(
                command[command.index("--state") + 1],
                str(root / ".runtime/planning"),
            )

    def assert_launch_rejected(self, home, *arguments):
        before = {p.relative_to(home): p.read_bytes() if p.is_file() else None
                  for p in home.rglob("*")}
        with contextlib.redirect_stderr(io.StringIO()) as errors, \
                patch.object(datapath, "run_checked") as dispatch, \
                patch.object(datapath.subprocess, "run") as process, \
                patch.object(datapath.subprocess, "Popen") as spawn, \
                patch.object(datapath, "start_source_watcher", create=True) as start_watcher, \
                patch.object(datapath, "stop_source_watcher", create=True) as stop_watcher, \
                patch.object(datapath, "discover_compose_instances") as discover, \
                self.assertRaises(SystemExit) as failure:
            self.invoke(*arguments, data_home=home)
        self.assertEqual(failure.exception.code, 2, errors.getvalue())
        dispatch.assert_not_called()
        process.assert_not_called()
        spawn.assert_not_called()
        start_watcher.assert_not_called()
        stop_watcher.assert_not_called()
        discover.assert_not_called()
        self.assertEqual(before, {p.relative_to(home): p.read_bytes() if p.is_file() else None
                                  for p in home.rglob("*")})
        return errors.getvalue()

    def test_launch_rejects_project_and_catalog_selection(self):
        for command in ("start", "restart", "dev"):
            with self.subTest(command=command), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                project = self.create_project(root)
                for selection in (("--project", str(project)),
                                  ("--catalog", str(project / "resources"), "--root", "main")):
                    with self.subTest(selection=selection[0]):
                        home = root / selection[0]
                        self.assert_launch_rejected(home, command, *selection)
                        self.assert_launch_rejected(
                            home, command, "--resource", str(project / "resources/main"),
                            "--work-dir", str(root / "install"), *selection,
                        )
                self.assertFalse((root / "install").exists())

    def test_launch_requires_both_directories_even_with_a_saved_binding(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.create_project(root)
            home = root / "state"
            ProjectBinding(home / "instances/chosen").bind(project, watch=False)
            install = root / "install"
            for command in ("start", "restart"):
                for options, missing in (
                    ((), ("--resource", "--work-dir", "--resource-store")),
                    (("--resource", str(project / "resources/main"), "--work-dir", str(install)), ("--resource-store",)),
                    (("--resource", str(project / "resources/main")), ("--work-dir",)),
                    (("--work-dir", str(install)), ("--resource",)),
                ):
                    with self.subTest(command=command, options=options):
                        errors = self.assert_launch_rejected(
                            home, command, "--instance", "chosen", *options,
                        )
                        for option in missing:
                            self.assertIn(option, errors)
                        self.assertFalse(install.exists())

    def test_plain_launch_never_discovers_an_instance_or_project(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.create_project(root)
            with patch.object(datapath, "default_project", return_value=project) as default:
                for command in ("start", "restart", "dev"):
                    with self.subTest(command=command):
                        self.assert_launch_rejected(root / command, command)
                default.assert_not_called()

    def test_image_preparation_flags_are_mutually_exclusive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.create_project(root)
            for command in ("start", "restart"):
                with self.subTest(command=command):
                    errors = self.assert_launch_rejected(
                        root / "state", command, "--instance", "chosen",
                        "--resource", str(project / "resources/main"), "--work-dir", str(root / "install"),
                        "--build-images", "--pull-images",
                    )
                    self.assertIn("--build-images", errors)
                    self.assertIn("--pull-images", errors)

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
                ]), \
                    patch.object(datapath.sys.stdin, "isatty", return_value=True), \
                    patch("builtins.input", return_value="n"), \
                    contextlib.redirect_stdout(output):
                datapath.main()

            self.assertIn("Cancelled.", output.getvalue())
            self.assertFalse((root / ".agents/skills/datapath-runtime").exists())


if __name__ == "__main__":
    unittest.main()
