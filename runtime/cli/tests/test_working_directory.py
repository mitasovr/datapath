"""Verify ownership and reuse of installation directories without starting services."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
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


def fixture(path):
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE evidence (id INTEGER)")
    return path.read_bytes()


class WorkingDirectoryTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.store = self.root / "empty store"
        self.store.mkdir()
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("DATAPATH_GRAPHQL_PORT", None)
        self.enterContext(patch.object(datapath, "run_checked", side_effect=self.dispatch))
        self.enterContext(patch.object(subprocess, "Popen", side_effect=AssertionError("Unexpected process")))
        self.enterContext(patch.object(manage, "port_available", return_value=True))
        self.enterContext(patch.object(manage, "build_metadata"))
        self.enterContext(patch.object(manage, "smoke_test"))
        self.enterContext(patch.object(manage, "start_resource_events"))
        self.compose = self.enterContext(patch.object(manage, "run"))
        self.deploy = self.enterContext(patch.object(manage, "deploy_resource"))

    def dispatch(self, command, **kwargs):
        self.assertEqual(Path(command[1]), RUNTIME / "data/scripts/manage.py")
        self.assertEqual(command[2], "start")
        with patch.object(sys, "argv", command[1:]):
            manage.main()

    def launch(self, source, work, name="local", action="start", inventory=None):
        command = ["datapath", action, "--resource", str(source), "--resource-store", str(self.store),
                   "--work-dir", str(work), "--instance", name, "--port", "40100"]
        errors = io.StringIO()
        with patch.object(sys, "argv", command), redirect_stdout(io.StringIO()), redirect_stderr(errors), \
                patch.object(datapath, "discover_compose_instances", return_value=inventory or datapath.ComposeInstances()):
            try:
                datapath.main()
            except SystemExit as error:
                if error.code == 2:
                    self.fail(errors.getvalue())
                raise

    def test_existing_database_uses_the_manifest_filename_in_the_working_directory(self):
        for owner, instance, folder, filename in (
            ("codex", "local", "codex", "sessions.sqlite"),
            ("tasktracker", "tracker", "main", "project-tasks.sqlite"),
        ):
            with self.subTest(owner=owner):
                work = self.root / folder
                work.mkdir()
                database = work / filename
                expected = fixture(database)
                inode = database.stat().st_ino
                self.deploy.reset_mock()
                self.launch(BASIC / owner, work, instance)
                self.deploy.assert_called_once()
                self.assertEqual(self.deploy.call_args.args[1], database)
                self.assertEqual(database.stat().st_ino, inode)
                self.assertEqual(database.read_bytes(), expected)
                self.assertEqual(list(work.rglob(filename)), [database])

    def test_unclaimed_directory_with_a_foreign_database_is_rejected(self):
        work = self.root / "private"
        work.mkdir()
        foreign = work / "sessions.sqlite"
        foreign.write_bytes(b"foreign database")
        with self.assertRaises((ValueError, RuntimeError, SystemExit)):
            self.launch(BASIC / "tasktracker", work)
        self.deploy.assert_not_called()
        self.compose.assert_not_called()
        self.assertEqual(foreign.read_bytes(), b"foreign database")
        self.assertFalse(list(work.rglob("project-tasks.sqlite")))

    def test_switching_ids_never_reuses_another_owners_database_with_the_same_name(self):
        work = self.root / "installation"
        work.mkdir()
        original = work / "sessions.sqlite"
        expected = fixture(original)
        self.launch(BASIC / "codex", work)
        peer = self.root / "different"
        (peer / "dbt").mkdir(parents=True)
        (peer / "dbt/dbt_project.yml").write_text("name: different\n")
        (peer / "index.json").write_text(json.dumps({
            "manifestVersion": 1, "id": "different", "version": "1.0.0",
            "storage": {"driver": "sqlite", "path": original.name},
        }))
        self.launch(peer, work, action="restart")
        separate = self.deploy.call_args.args[1]
        self.assertTrue(separate.is_relative_to(work))
        self.assertNotEqual(separate.parent, work)
        self.assertEqual(separate.name, original.name)
        self.assertFalse(separate.exists())
        separate.write_bytes(b"separate")
        self.launch(BASIC / "codex", work, action="restart")
        self.assertEqual(self.deploy.call_args.args[1], original)
        self.assertEqual(original.read_bytes(), expected)
        self.assertEqual(separate.read_bytes(), b"separate")
        self.assertEqual(self.deploy.call_count, 3)

    def test_another_instance_cannot_claim_the_same_directory_even_when_stopped(self):
        work = self.root / "installation"
        self.launch(BASIC / "codex", work)
        self.compose.reset_mock()
        self.deploy.reset_mock()
        with self.assertRaises((ValueError, RuntimeError, SystemExit)):
            self.launch(BASIC / "tasktracker", work, name="tracker")
        self.compose.assert_not_called()
        self.deploy.assert_not_called()
        self.assertFalse(list(work.rglob("project-tasks.sqlite")))

    def test_compose_discovery_preserves_explicit_stopped_instance_locations(self):
        rows = []
        for name, folder, status in (("local", "codex", "running(4)"), ("tracker", "main", "exited(4)")):
            config = self.root / folder / ".runtime" / name / "storage.compose.json"
            config.parent.mkdir(parents=True)
            config.write_text("{}")
            (config.parent / "runtime.env").write_text("DATAPATH_GRAPHQL_PORT=4328\n")
            (config.parent / "instance.json").write_text(json.dumps({"instance":name,"resource":folder}))
            rows.append({"Name": "datapath-" + name, "Status": status,
                         "ConfigFiles": f"{RUNTIME}/data/compose.yaml,{config}"})
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 0, stdout=json.dumps(rows))) as run:
            self.assertEqual(datapath.instance_state(None, "status"), self.root / "codex/.runtime/local")
            self.assertEqual(datapath.instance_state("tracker"), self.root / "main/.runtime/tracker")
            self.assertEqual(datapath.instance_state("local"), self.root / "codex/.runtime/local")
            for call in run.call_args_list:
                self.assertIn("--all", call.args[0])


    def test_rejects_unmanaged_data_before_claiming_storage(self):
        for name in ("codex/user.txt", "codex/.runtime/tracker/instance.json", "other.txt"):
            work = self.root / str(len(name))
            foreign = work / name
            foreign.parent.mkdir(parents=True)
            foreign.write_text("foreign")
            if name == "other.txt":
                (work / "sessions.sqlite").write_bytes(b"original")
            with self.subTest(path=name), self.assertRaises((ValueError, RuntimeError)):
                self.launch(BASIC / "codex", work)
            self.assertEqual(foreign.read_text(), "foreign")
            self.assertFalse((work / ".runtime/local/runtime.env").exists())
            self.assertFalse((work / ".runtime/existing-database.json").exists())
        self.deploy.assert_not_called()
        self.compose.assert_not_called()

    def test_config_cannot_rewrite_the_live_port_outside_launch(self):
        state = self.root / ".runtime/local"
        state.mkdir(parents=True)
        (state / "instance.json").write_text(json.dumps({"instance":"local","resource":"demo"}))
        env = state / "runtime.env"
        env.write_text("DATAPATH_GRAPHQL_PORT=40100\n")
        with self.assertRaisesRegex(ValueError, "--port"):
            manage.configure_port(state, 40101)
        self.assertEqual(env.read_text(), "DATAPATH_GRAPHQL_PORT=40100\n")

    def test_restart_cannot_overwrite_running_instance_with_missing_metadata(self):
        work = self.root / "work"
        state = work / ".runtime/local"
        state.mkdir(parents=True)
        (state / "storage.compose.json").write_text("{}")
        (state / "runtime.env").write_text("DATAPATH_GRAPHQL_PORT=40100\n")
        inventory = datapath.ComposeInstances()
        inventory["local"] = "running(4)"
        inventory.locations["local"] = state
        with patch.object(datapath, "run_checked") as dispatch:
            with self.assertRaisesRegex(RuntimeError, "configuration"):
                self.launch(BASIC / "codex", work, action="restart", inventory=inventory)
            dispatch.assert_not_called()

    def test_unresolved_gateway_does_not_block_other_instances(self):
        state = self.root / "work/.runtime/local"
        state.mkdir(parents=True)
        (state / "storage.compose.json").write_text("{}")
        (state / "instance.json").write_text(json.dumps({"instance":"local","resource":"demo"}))
        (state / "runtime.env").write_text("DATAPATH_GRAPHQL_PORT=4328\n")
        rows = [
            {"Name":"datapath-stale", "Status":"exited(2)",
             "ConfigFiles":"/a/.runtime/stale/storage.compose.json,/b/.runtime/stale/storage.compose.json"},
            {"Name":"datapath-local", "Status":"running(4)", "ConfigFiles":str(state / "storage.compose.json")},
        ]
        with patch.object(subprocess, "run", side_effect=[
            subprocess.CompletedProcess([], 0, stdout=json.dumps(rows)),
            subprocess.CompletedProcess([], 0, stdout=""),
        ]):
            inventory = datapath.discover_compose_instances()
        values = datapath.instance_inventory(inventory)
        self.assertEqual([item["name"] for item in values], ["local", "stale"])
        self.assertEqual(values[0]["port"], 4328)
        self.assertIn("diagnostic", values[1])
        self.assertNotIn("stale", inventory.locations)

    def test_retired_profile_does_not_override_active_gateway(self):
        new = self.root / "codex/.runtime/local"
        new.mkdir(parents=True)
        (new / "storage.compose.json").write_text("{}")
        (new / "instance.json").write_text(json.dumps({"instance":"local","resource":"demo"}))
        (new / "runtime.env").write_text("DATAPATH_GRAPHQL_PORT=4328\n")
        old = self.root / "legacy/instances/local"
        for entries in [(new, old), (old, new)]:
            config = ",".join(str(folder / "storage.compose.json") for folder in entries)
            rows = [{"Name":"datapath-local", "Status":"exited(1), running(4)", "ConfigFiles":config}]
            with patch.object(subprocess, "run", side_effect=[
                subprocess.CompletedProcess([], 0, stdout=json.dumps(rows)),
                subprocess.CompletedProcess([], 0, stdout=str(new / "storage.compose.json")+"\n"),
            ]):
                self.assertEqual(datapath.instance_state("local"), new)


if __name__ == "__main__":
    unittest.main()
