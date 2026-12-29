"""CLI through compilation and service planning, without a running instance."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import sys
import sqlite3
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch

RUNTIME = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RUNTIME / "cli"), str(RUNTIME / "data/scripts")]
import datapath
import manage

BASIC = RUNTIME.parent / "examples/basic/.datapath/resources"


def read(path):
    return json.loads(path.read_text())


def fixture(path):
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE evidence (id INTEGER)")
    return path.read_bytes()


class RootLaunchTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.store = self.home / "store"
        self.store.mkdir()
        self.work = self.home / "private"
        self.state = self.work / ".runtime/chosen"
        self.launches = []
        self.real_run = manage.run
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("DATAPATH_GRAPHQL_PORT", None)
        self.enterContext(patch.object(datapath, "discover_compose_instances", return_value={}))
        self.enterContext(patch.object(datapath, "run_checked", side_effect=self.manage))
        self.enterContext(patch.object(manage, "run", side_effect=self.process))
        self.enterContext(patch.object(manage, "port_available", return_value=True))
        for method in ("deploy_resource", "deploy_duckdb", "start_resource_events"):
            self.enterContext(patch.object(manage, method))
        self.enterContext(patch.object(manage, "graphql_request", return_value={"data":{"__typename":"Query"}}))

    def process(self, command, **kwargs):
        if command[0] == sys.executable:
            self.assertIn(Path(command[1]).name, {"compile_resources.py", "build_metadata.py"})
            return self.real_run(command, capture=True, **kwargs)
        self.assertEqual(command[:2], ["docker", "compose"])
        self.launches.append(command)

    def manage(self, command, **kwargs):
        self.assertNotIn("--project", command)
        with patch.object(sys, "argv", command[1:]):
            manage.main()

    def cli(self, action, resource, *options, name="chosen"):
        arguments = ["datapath", action, "--resource", str(resource), "--resource-store", str(self.store)]
        if action != "validate":
            arguments.extend(["--work-dir", str(self.work), "--port", "40100"])
            if name:
                arguments.extend(["--instance", name])
        with patch.object(sys, "argv", [*arguments, *options]), redirect_stdout(io.StringIO()) as output:
            datapath.main()
        return output.getvalue()

    def test_only_selected_resource_and_its_storage(self):
        for name in ("main","tasktracker","codex","table_browser","hacker_news","todolist"):
            with self.subTest(root=name):
                self.work = self.home / name
                self.cli("start", BASIC / name, name=name)
                state = self.work / ".runtime" / name
                compiled = state / "compiled"
                self.assertEqual([r["id"] for r in read(compiled / "resources.json")], [name])
                index = read(compiled / "frontend/index.json")
                entry, = index["resources"]
                self.assertEqual(entry["id"], name)
                self.assertFalse(entry.get("prefix"))
                self.assertNotIn("workerQueryFields", read(compiled / "frontend" / entry["file"]))
                self.assertEqual("duckdb-connector" in self.launches[-1], name == "hacker_news")
                if name == "tasktracker":
                    mounts = read(state / "storage.compose.json")["services"]["form-api"]["volumes"]
                    self.assertEqual([v["source"] for v in mounts], [str(self.work / name)])
        self.assertFalse((self.home / "unused").exists())

    def test_restart_switches_resources_and_preserves_id_specific_data(self):
        self.cli("start", BASIC / "tasktracker", "--base-path", "/org/tasks")
        before = self.work / "tasktracker/project-tasks.sqlite"
        expected = fixture(before)
        self.assertEqual(manage.runtime_endpoint(self.state / "runtime.env"), "http://127.0.0.1:40100/org/tasks")
        self.cli("restart", BASIC / "main", "--base-path", "/")
        self.assertEqual(manage.runtime_endpoint(self.state / "runtime.env"), "http://127.0.0.1:40100")
        self.assertNotIn("tasktracker", (self.state / "storage.compose.json").read_text())
        self.assertFalse(list((self.state / "compiled").rglob("tasktracker.json")))
        self.cli("restart", BASIC / "tasktracker")
        self.assertEqual(before.read_bytes(), expected)
        self.assertEqual(sum("up" in command for command in self.launches), 3)

    def test_explicit_image_modes_and_optional_name(self):
        self.cli("start", BASIC / "main", name=None)
        self.assertFalse(any("build" in c or "pull" in c for c in self.launches))
        self.assertTrue((self.work / ".runtime/main/compiled").is_dir())
        for action in ("build","pull"):
            self.cli("restart", BASIC / "main", "--" + action + "-images", name=None)
            self.assertTrue(any(action in c for c in self.launches))

    def test_ui_less_resource_needs_no_catalog_or_project(self):
        folder = self.home / "package"
        folder.mkdir()
        (folder / "index.json").write_text(json.dumps({"manifestVersion":1,"id":"app","version":"1.0.0"}))
        self.assertTrue(json.loads(self.cli("validate", folder, "--json"))["valid"])
        self.assertFalse(self.work.exists())
        self.cli("start", folder)
        self.assertNotIn("ui", read(self.state / "compiled/frontend/resources/app.json"))

    def test_invalid_inputs_before_state_changes(self):
        for resource, options in ((BASIC.parent, ()), (BASIC / "main", ("--base-path","/../x"))):
            with self.subTest(path=resource), self.assertRaises((SystemExit, ValueError, RuntimeError)):
                self.cli("start", resource, *options)
            self.assertFalse(self.work.exists())
        self.assertFalse(self.launches)

    def test_internal_manager_rejects_project_start_and_promotion(self):
        for action in ("start","promote"):
            with patch.object(sys, "argv", ["manage.py", action, "--project", str(BASIC.parent),
                                           "--state", str(self.state), "--instance", "chosen"]), \
                    patch.object(manage, "start_runtime") as start, \
                    redirect_stderr(io.StringIO()), self.assertRaises((SystemExit, ValueError)):
                manage.main()
            start.assert_not_called()
            self.assertFalse(self.state.exists())

    def test_dependency_closure_validates_before_restart_and_never_installs_sources(self):
        def package(key, deps):
            directory = self.store / key / "1.0.0"
            directory.mkdir(parents=True)
            (directory / "index.json").write_text(json.dumps({
                "manifestVersion": 1, "id": key, "version": "1.0.0", "dependencies": deps,
            }))
            return directory
        a = package("root", {"middle": "1.0.0"})
        b = package("middle", {"leaf": "1.0.0"})
        c = package("leaf", {})
        package("unrelated", {"missing": "2.0.0"})
        self.cli("start", a)
        records = read(self.state / "compiled/resources.json")
        self.assertEqual([r["path"] for r in records], [str(c), str(b), str(a)])
        self.assertFalse(list(self.work.rglob("middle/index.json")))
        before = read(self.state / "instance.json")
        calls = len(self.launches)
        for invalid in ({"version": "1.1.0"}, {"id":"wrong"}, {"dependencies":{"root":"1.0.0"}},
                        {"dependencies":{"middle":"2.0.0"}}, {"dependencies":{"absent":"2.0.0"}}):
            (c / "index.json").write_text(json.dumps(
                {"manifestVersion":1,"id":"leaf","version":"1.0.0",**invalid}))
            for command in ("validate", "restart", "dev"):
                with self.subTest(command=command, invalid=invalid), self.assertRaises(SystemExit):
                    self.cli(command, a)
            self.assertEqual(read(self.state / "instance.json"), before)
            self.assertEqual(len(self.launches), calls)

    def test_real_budget_uses_explicit_uploader_only(self):
        package = self.store / "uploader" / "0.1.0"
        package.parent.mkdir()
        package.symlink_to(BASIC / "uploader", target_is_directory=True)
        self.cli("start", BASIC / "personal_budget")
        compiled = self.state / "compiled"
        self.assertEqual([r["id"] for r in read(compiled / "resources.json")], ["uploader", "personal_budget"])
        self.assertEqual(read(compiled / "dbt/events.json")["personal_budget"]["attachments"], ["uploader"])
        self.assertEqual(read(compiled / "frontend/index.json")["defaultResource"], "personal_budget")
        self.assertTrue((compiled / "dbt/uploader/dbt").samefile(BASIC / "uploader/dbt"))
        self.assertNotIn("tasktracker", (self.state / "storage.compose.json").read_text())

    def test_interactive_default_asks_for_missing_arguments_only(self):
        for args, answers in (
            ([], [str(BASIC / "main"), str(self.store), str(self.work), "40987", "chosen", "/org/demo"]),
            (["--resource", str(BASIC / "main"), "--work-dir", str(self.work),
              "--instance", "chosen", "--base-path", "/org/demo"], [str(self.store), "40987"]),
        ):
            with patch.object(sys, "argv", ["datapath", *args]), patch.object(sys.stdin, "isatty", return_value=True), \
                    patch("builtins.input", side_effect=answers) as prompts, patch.object(manage, "port_available", return_value=True):
                datapath.main()
            self.assertEqual(prompts.call_count, len(answers))
            self.assertEqual(manage.runtime_endpoint(self.state / "runtime.env"), "http://127.0.0.1:40987/org/demo")

    def test_port_must_be_explicit_valid_and_free(self):
        argv = ["datapath", "start", "--resource", str(BASIC / "main"), "--resource-store", str(self.store),
                "--work-dir", str(self.work)]
        for extra in ([], ["--port","0"], ["--port","65536"], ["--port","40321"]):
            with patch.object(sys, "argv", argv+extra), patch.object(sys.stdin, "isatty", return_value=False), \
                    patch.object(manage, "port_available", return_value=False), \
                    self.assertRaises((ValueError, SystemExit)), redirect_stderr(io.StringIO()):
                datapath.main()
            self.assertFalse(self.launches)

    def test_failed_restart_restores_prior_snapshot_and_port(self):
        self.cli("start", BASIC / "main", "--base-path", "/old")
        binding = read(self.state / "instance.json")
        with patch.object(manage, "smoke_test", side_effect=[RuntimeError("failed smoke"), None]):
            with self.assertRaises(RuntimeError):
                self.cli("restart", BASIC / "tasktracker", "--base-path", "/new", "--port", "40989")
        self.assertEqual(read(self.state / "instance.json"), binding)
        self.assertEqual(manage.runtime_endpoint(self.state / "runtime.env"), "http://127.0.0.1:40100/old")
        self.assertEqual(read(self.state / "compiled/frontend/index.json")["defaultResource"], "main")

    def test_stopped_instance_cannot_reclaim_occupied_saved_port(self):
        self.cli("start", BASIC / "main")
        binding = read(self.state / "instance.json")
        with patch.object(manage, "port_available", return_value=False), self.assertRaises((ValueError,RuntimeError)):
            self.cli("restart", BASIC / "tasktracker")
        self.assertEqual(read(self.state / "instance.json"), binding)
