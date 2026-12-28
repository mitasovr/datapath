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
from datapath import init_project
from management_store import Store, compile_project, install_frontend
from project_binding import ProjectBinding
from resource_package import pack, unpack, Problem

TRACKER = CLI.parents[1] / "examples/basic/.datapath/resources/tasktracker"


class BackendDeploy(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        init_project(root)
        self.project = root / ".datapath"
        self.state = root / "state"
        ProjectBinding(self.state).bind(self.project, watch=False)
        compile_project(self.project, self.state / "compiled")
        self.store = Store(self.state, "http://localhost")
        self.store.instance = "local"
        self.store.trusted_backend = True

    def apply(self, validate=False, body=None, match=None, delete=False):
        if body is None:
            body = pack(TRACKER)[1]
        return self.store.apply("tasktracker", body, match, None if match else "*",
                                delete, validate, install_frontend)

    def test_tracker_package_and_validation(self):
        key, body = pack(TRACKER)
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            self.assertIn("dbt/models/task_timeline.sql", z.namelist())
            self.assertNotIn("ui/app.jsx", z.namelist())
            self.assertIn("schemas/task-event.schema.json", z.namelist())
        with self.assertRaises(Problem):
            unpack(body, self.state / "untrusted", key)
        self.assertTrue(self.apply(validate=True)[1]["valid"])
        self.assertNotIn("tasktracker", self.store.catalog())
        self.store.trusted_backend = False
        with self.assertRaises(Problem):
            self.apply()

    def test_tracker_lifecycle(self):
        with patch("management_backend.require_healthy"), patch("manage.stop_runtime"), patch("manage.start_runtime") as start:
            self.assertEqual(self.apply()[0], 201)
            registry = self.state / "compiled/form-api/data-types.json"
            self.assertIn("project_task_event", json.loads(registry.read_text()))
            self.assertEqual(start.call_args.args[2], "local")
            tag = '"' + self.store.catalog()["tasktracker"]["revision"] + '"'
            self.assertEqual(self.apply(match=tag)[0], 200)
            tag = '"' + self.store.catalog()["tasktracker"]["revision"] + '"'
            self.assertEqual(self.apply(match=tag, delete=True)[0], 200)
            self.assertNotIn("project_task_event", json.loads(registry.read_text()))
            self.assertNotIn("tasktracker", self.store.catalog())

    def test_start_failure_restores_database_and_project(self):
        with patch("management_backend.require_healthy"), patch("manage.stop_runtime"), patch("manage.start_runtime") as start:
            self.apply()
            tag = '"' + self.store.catalog()["tasktracker"]["revision"] + '"'
            import manage
            db = manage.resource_data_roots(self.project, self.state)["tasktracker"] / "project-tasks.sqlite"
            db.parent.mkdir(exist_ok=True, parents=True)
            with sqlite3.connect(db) as conn:
                conn.execute("CREATE TABLE evidence (n INTEGER)")
                conn.execute("INSERT INTO evidence VALUES (7)")
            conn.close()
            calls = []
            def activate(*args, **kwargs):
                calls.append(args[2])
                if len(calls) == 1:
                    with sqlite3.connect(db) as conn:
                        conn.execute("DELETE FROM evidence")
                    conn.close()
                    raise RuntimeError("smoke failed")
            start.side_effect = activate
            with self.assertRaisesRegex(Problem, "restored"):
                self.apply(match=tag)
            self.assertEqual(calls, ["local", "local"])
            self.assertEqual(self.store.catalog()["tasktracker"]["revision"], tag.strip('"'))
            with sqlite3.connect(db) as conn:
                self.assertEqual(conn.execute("SELECT n FROM evidence").fetchone(), (7,))
            conn.close()

    def test_retained_database_cannot_be_reattached(self):
        manifest = json.loads((self.project / "project.json").read_text())
        data = self.project.parent / "data"
        manifest["data"] = {"path": "../data"}
        (self.project / "project.json").write_text(json.dumps(manifest))
        db = data / "tasktracker/project-tasks.sqlite"
        db.parent.mkdir(parents=True)
        db.write_bytes(b"retained")
        with self.assertRaisesRegex(Problem, "Retained database"):
            self.apply(validate=True)
        self.assertEqual(db.read_bytes(), b"retained")

    def test_incomplete_recovery_blocks_writes(self):
        with patch("management_backend.require_healthy"), patch("manage.stop_runtime"), patch(
                "manage.start_runtime", side_effect=RuntimeError("unavailable")):
            with self.assertRaisesRegex(Problem, "Recovery incomplete"):
                self.apply()
            with self.assertRaisesRegex(Problem, "Pending backend recovery"):
                self.apply()
        self.assertTrue((self.state / "management-recovery/databases.json").exists())

    def test_unrelated_backend_edits_are_not_published(self):
        with patch("management_backend.require_healthy"), patch("manage.stop_runtime"), patch("manage.start_runtime"):
            self.apply()
        tag = '"' + self.store.catalog()["tasktracker"]["revision"] + '"'
        model = self.project / "resources/tasktracker/dbt/models/task_timeline.sql"
        model.write_text("SELECT 1")
        with self.assertRaisesRegex(Problem, "unpublished local edits"):
            self.apply(match=tag)
        self.assertEqual(model.read_text(), "SELECT 1")

    def test_project_file_does_not_authorize_reattaching_an_unknown_schema(self):
        import manage
        from management_backend import validate_backend
        candidate = self.state / "candidate"
        registry = candidate / "duckdb"
        registry.mkdir(parents=True)
        spec = {"managed":True, "ownerSchema":"dp_notes",
                "storage":{"driver":"duckdb", "path":"project.duckdb"}}
        (registry / "notes.json").write_text(json.dumps(spec))
        db = manage.project_database(manage.resource_data_roots(self.project, self.state))
        db.parent.mkdir(parents=True)
        db.write_bytes(b"retained")
        with self.assertRaisesRegex(Problem, "Retained database"):
            validate_backend(self.store, candidate, self.project, "notes")
