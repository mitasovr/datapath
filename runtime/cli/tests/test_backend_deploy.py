from contextlib import closing
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))
sys.path.insert(0, str(CLI.parent / "data/scripts"))
from compile_resources import compile_application
import manage
from management_store import Store
from resource_package import pack, unpack, Problem

BASIC = CLI.parents[1] / "examples/basic"
TRACKER = BASIC / "tasktracker"


class BackendDeploy(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.library = self.root / "library"
        self.library.mkdir()
        self.work = self.root / "work"
        self.state = self.work / ".runtime/local"
        self.state.mkdir(parents=True)
        (self.work / "main").mkdir()
        self.source = self.root / "source"
        unpack(pack(BASIC / "main")[1], self.source, "main")
        self.binding = self.state / "instance.json"
        self.binding.write_text(json.dumps({
            "instance": "local", "resource": "main", "source": str(self.source), "revision": "seed", "store": str(self.library),
        }))
        compile_application(self.source, self.state / "compiled", "main", "local")
        self.mock("management_backend.require_healthy")
        self.stop = self.mock("manage.stop_runtime")
        self.start = self.mock("manage.start_runtime")
        self.store = Store(self.state, "http://localhost")
        self.store.instance = "local"
        self.store.trusted_backend = True
        self.db = self.work / "tasktracker/project-tasks.sqlite"
        self.private = self.work / ".runtime-data/tasktracker"
        self.registry = self.state / "compiled/form-api/data-types.json"

    def mock(self, name):
        context = patch(name)
        self.addCleanup(context.stop)
        return context.start()

    def tag(self):
        item, = self.store.catalog().values()
        return '"' + item["revision"] + '"'

    def apply(self, source=TRACKER, *, validate=False):
        key, body = pack(source)
        return self.store.apply(key, body, None if validate else self.tag(), None,
                                False, validate, None)

    def seed_database(self):
        self.db.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("CREATE TABLE evidence (n INTEGER)")
            conn.execute("INSERT INTO evidence VALUES (7)")
            conn.commit()

    def check_database(self):
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True)) as conn:
            self.assertEqual(conn.execute("SELECT n FROM evidence").fetchall(), [(7,)])

    def test_tracker_package_and_validation(self):
        key, body = pack(TRACKER)
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            self.assertIn("dbt/models/task_timeline.sql", z.namelist())
            self.assertIn("ui/app.jsx", z.namelist())
            self.assertIn("schemas/task-event.schema.json", z.namelist())
        with self.assertRaises(Problem):
            unpack(body, self.state / "untrusted", key)
        self.assertTrue(self.apply(validate=True)[1]["valid"])
        self.assertEqual(list(self.store.catalog()), ["main"])
        self.assertFalse(self.private.exists())
        self.assertFalse(self.db.parent.exists())
        self.store.trusted_backend = False
        with self.assertRaisesRegex(Problem, "trusted-backend"):
            self.apply()
        self.stop.assert_not_called()
        self.start.assert_not_called()

    def test_untrusted_operator_cannot_replace_a_running_backend(self):
        self.apply()
        self.stop.reset_mock()
        self.store.trusted_backend = False
        with self.assertRaises(Problem):
            self.apply(BASIC / "main")
        self.stop.assert_not_called()
        self.assertEqual(list(self.store.catalog()), ["tasktracker"])

    def test_budget_release_cannot_attach_another_resources_database(self):
        (self.work / "uploader").mkdir()
        for validate in (True, False):
            with self.subTest(validate=validate):
                with self.assertRaises(Problem) as failure:
                    self.apply(BASIC / "personal_budget", validate=validate)
                self.assertEqual(failure.exception.status, 422)
        self.assertEqual(list(self.store.catalog()), ["main"])
        self.stop.assert_not_called()

    def test_model_only_dependency_requires_trust_on_install_and_replacement(self):
        archive = self.root / "app"
        unpack(pack(BASIC / "main")[1], archive, "main")
        path = archive / "index.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "dependencies": {"stock": "0.1.0"}}))
        provider = self.library / "stock/0.1.0"
        (provider / "dbt/models").mkdir(parents=True)
        (provider / "dbt/models/items.sql").write_text("select 1 as id")
        (provider / "index.json").write_text(json.dumps(
            {"manifestVersion": 1, "id": "stock", "version": "0.1.0"}))
        self.store.trusted_backend = False
        with self.assertRaisesRegex(Problem, "trusted-backend"):
            self.apply(archive, validate=True)
        self.store.trusted_backend = True
        self.apply(archive)
        self.store.trusted_backend = False
        with self.assertRaisesRegex(Problem, "trusted-backend"):
            self.apply(BASIC / "main", validate=True)
        # A local checkout may have changed after compilation.
        (provider / "dbt").rename(provider / "removed")
        with self.assertRaisesRegex(Problem, "trusted-backend"):
            self.apply(BASIC / "main", validate=True)

    def test_dependency_must_be_present_and_trusted_before_activation(self):
        archive = self.root / "app"
        unpack(pack(BASIC / "main")[1], archive, "main")
        path = archive / "index.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "dependencies":{"uploader":"0.1.0"}}))
        for validate in (True, False):
            with self.assertRaises(Problem):
                self.apply(archive, validate=validate)
        provider = self.library / "uploader/0.1.0"
        provider.parent.mkdir()
        provider.symlink_to(BASIC / "uploader", target_is_directory=True)
        self.store.trusted_backend = False
        with self.assertRaisesRegex(Problem, "trusted-backend"):
            self.apply(archive)
        self.stop.assert_not_called()
        self.store.trusted_backend = True
        self.assertTrue(self.apply(archive, validate=True)[1]["valid"])
        self.assertEqual(self.apply(archive)[0], 200)
        self.assertIn("uploader_file", json.loads(self.registry.read_text()))
        self.store.trusted_backend = False
        with self.assertRaisesRegex(Problem, "trusted-backend"):
            self.apply(BASIC / "main")

    def test_budget_replacement_uses_its_packaged_models_and_the_versioned_store(self):
        provider = self.library / "uploader/0.1.0"
        provider.parent.mkdir()
        provider.symlink_to(BASIC / "uploader", target_is_directory=True)
        self.assertTrue(self.apply(BASIC / "personal_budget", validate=True)[1]["valid"])
        self.assertEqual(self.apply(BASIC / "personal_budget")[0], 200)
        models = self.state / "compiled/dbt"
        self.assertTrue((models / "uploader/dbt").samefile(provider / "dbt"))
        budget = models / "personal_budget/dbt"
        self.assertTrue((budget / "macros/transaction_identity.sql").is_file())
        self.assertTrue(list(budget.rglob("*.pdf-extract.yaml")))
        self.assertTrue(list(budget.rglob("*.schema.json")))
        self.assertEqual(list(self.store.catalog()), ["personal_budget"])

    def test_tracker_lifecycle_reuses_only_its_own_data(self):
        self.assertEqual(self.apply()[0], 200)
        self.assertIn("project_task_event", json.loads(self.registry.read_text()))
        self.assertEqual(self.start.call_args.args[2], "local")
        self.assertTrue((self.private / "storage.json").is_file())
        self.seed_database()
        first = self.tag()
        self.assertEqual(self.apply()[0], 200)
        self.assertNotEqual(self.tag(), first)
        self.check_database()
        self.assertEqual(self.apply(BASIC / "main")[0], 200)
        self.assertNotIn("project_task_event", json.loads(self.registry.read_text()))
        self.assertEqual(list(self.store.catalog()), ["main"])
        self.check_database()
        self.assertEqual(self.apply()[0], 200)
        source = Path(json.loads(self.binding.read_text())["source"])
        roots = manage.resource_data_roots(source, self.state)
        self.assertEqual(roots["tasktracker"], self.db.parent)
        self.assertEqual(roots["@project"], self.private)
        self.check_database()

    def test_delete_discards_inactive_database_and_private_state_only(self):
        self.apply()
        self.seed_database()
        queue = self.private / "resource-events.sqlite"
        queue.write_bytes(b"old checkpoints")
        self.apply(BASIC / "main")
        sentinel = self.work / "main/preserved"
        sentinel.write_text("active")
        status, _ = self.store.apply("tasktracker", b"", self.tag(), None, True, False, None)
        self.assertEqual(status, 200)
        self.assertFalse(self.db.parent.exists())
        self.assertFalse(self.private.exists())
        self.assertEqual(sentinel.read_text(), "active")
        self.assertEqual(self.apply()[0], 200)
        self.assertFalse(queue.exists())
        self.assertFalse(self.db.exists())  # Runtime startup is mocked.

    def test_managed_duckdb_is_private_to_the_reactivated_package(self):
        news = BASIC / "hacker_news"
        self.apply(news)
        source = Path(json.loads(self.binding.read_text())["source"])
        db = manage.project_database(manage.resource_data_roots(source, self.state))
        self.assertTrue(db.is_relative_to(self.work / ".runtime-data/hacker_news"))
        db.parent.mkdir(exist_ok=True, parents=True)
        db.write_bytes(b"retained duckdb")
        self.apply()
        self.assertFalse((self.state / "compiled/duckdb").exists())
        self.assertFalse((self.private / "duckdb/project.duckdb").exists())
        self.apply(news)
        self.assertEqual(db.read_bytes(), b"retained duckdb")
        self.assertNotIn("project_task_event", json.loads(self.registry.read_text()))

    def test_start_failure_restores_retained_database_and_previous_binding(self):
        self.apply()
        self.seed_database()
        self.apply(BASIC / "main")
        self.check_failed_activation("main")
        self.assertNotIn("project_task_event", json.loads(self.registry.read_text()))

    def test_same_id_failure_restores_the_original_database_and_revision(self):
        self.apply()
        self.seed_database()
        self.check_failed_activation("tasktracker")
        self.assertIn("project_task_event", json.loads(self.registry.read_text()))

    def check_failed_activation(self, previous_id):
        binding = json.loads(self.binding.read_text())
        previous = self.tag()
        calls = []

        def activate(source, state, instance, **kwargs):
            calls.append((json.loads((source / "index.json").read_text())["id"], instance))
            manage.resource_data_roots(source, state)
            if len(calls) == 1:
                with closing(sqlite3.connect(self.db)) as conn:
                    conn.execute("DELETE FROM evidence")
                    conn.commit()
                raise RuntimeError("smoke failed")

        self.start.side_effect = activate
        with self.assertRaises(Problem) as failure:
            self.apply()
        self.assertEqual(failure.exception.status, 500)
        self.assertEqual(calls, [("tasktracker", "local"), (previous_id, "local")])
        self.assertEqual(json.loads(self.binding.read_text()), binding)
        self.assertEqual(self.tag(), previous)
        self.check_database()

    def test_incompatible_storage_cannot_replace_a_retained_database(self):
        self.apply()
        self.seed_database()
        self.apply(BASIC / "main")
        replacement = self.root / "changed"
        unpack(pack(TRACKER)[1], replacement, "tasktracker", trusted=True)
        path = replacement / "index.json"
        manifest = json.loads(path.read_text())
        manifest["storage"]["path"] = "elsewhere.sqlite"
        path.write_text(json.dumps(manifest))
        self.stop.reset_mock()
        with self.assertRaises(Problem) as failure:
            self.apply(replacement)
        self.assertEqual(failure.exception.status, 409)
        self.stop.assert_not_called()
        self.check_database()
        self.assertFalse((self.db.parent / "elsewhere.sqlite").exists())

    def test_incomplete_recovery_blocks_writes(self):
        self.start.side_effect = RuntimeError("unavailable")
        with self.assertRaises(Problem) as failure:
            self.apply()
        self.assertEqual(failure.exception.status, 503)
        self.assertTrue((self.state / "management-recovery/databases.json").exists())
        self.stop.reset_mock()
        with self.assertRaises(Problem) as retry:
            self.apply()
        self.assertEqual(retry.exception.status, 503)
        self.stop.assert_not_called()


class ListenerIdentity(unittest.TestCase):
    def test_old_listener_cannot_target_another_working_directory(self):
        import management_backend
        from types import SimpleNamespace
        store = SimpleNamespace(instance="local", base_url="http://127.0.0.1:3281", state=Path("/old/.runtime/local"))
        status = {"endpoint_healthy":True,"endpoint":store.base_url,"state":"running","workDir":"/new"}
        with patch.object(management_backend.subprocess, "run",
                          return_value=SimpleNamespace(returncode=0, stdout=json.dumps(status))), self.assertRaises(Problem):
            management_backend.require_healthy(store)
