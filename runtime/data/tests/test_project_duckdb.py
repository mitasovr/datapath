"""Project isolation, deployment locks and offline cutover on disposable data."""
import fcntl
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import manage
from compile_resources import emit_compiled


class ProjectStorage(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.source = self.root / "beta"
        self.state = manage.bind_instance(self.source, self.root / "work", "test", "beta")
        self.registry = self.state / "compiled/duckdb"
        self.registry.mkdir(parents=True)
        for owner in ("alpha", "beta"):
            resource = self.root / owner
            resource.mkdir()
            (resource / "index.json").write_text(json.dumps({"id": owner}))
            spec = {"managed": True, "ownerSchema": "dp_" + owner, "legacyPath": "old.duckdb",
                    "storage": {"driver": "duckdb", "path": "project.duckdb"}}
            (self.registry / f"{owner}.json").write_text(json.dumps(spec))
            (self.state / "compiled/duckdb-dbt" / owner / "dbt").mkdir(parents=True)
        (self.state / "compiled/resources.json").write_text(json.dumps([
            {"id": name, "path": str(self.root / name)} for name in ("alpha", "beta")
        ]))
        self.roots = manage.application_storage(self.source, self.state, self.state / "compiled", "beta", register=True)

    def test_old_image_and_unreconciled_legacy_cannot_publish(self):
        db = self.database()
        db.write_bytes(b"old")
        def models_only(args, environment):
            folder = Path(next(a[:-4] for a in args if a.endswith(":/db")))
            work = Path(next(a.split(":")[0] for a in args if a.endswith(":/resource:ro")))
            (folder / ".validated").write_text(json.loads((work / "mounts.json").read_text())["ownerSchema"])
            (folder / db.name).write_bytes(b"missing seeds")

        with patch.object(manage, "run", side_effect=models_only):
            with self.assertRaisesRegex(ValueError, "validation"):
                manage.deploy_duckdb(self.source, self.state, {}, {})
        self.assertEqual(db.read_bytes(), b"old")
        with patch.object(manage, "run") as build:
            with self.assertRaisesRegex(ValueError, "validation"):
                manage.deploy_duckdb(self.source, self.state, {}, {})
            old = self.roots["beta"] / "duckdb/old.duckdb"
            old.parent.mkdir(parents=True)
            old.write_bytes(b"events")
            build.reset_mock()
            with self.assertRaisesRegex(ValueError, "migrat"):
                manage.deploy_duckdb(self.source, self.state, {}, {})
            build.assert_not_called()

    def test_namespace_collision(self):
        items = [{"resource":{"id":owner},"subgraph":None,"frontend":{"id":owner},
                  "duckdb":{"managed":True,"rest":{"crm":{"schema":"orders"}}}}
                 for owner in ("alpha","beta")]
        with self.assertRaisesRegex(ValueError, "schema"):
            emit_compiled(items, self.root / "out", "beta", {})

    def database(self):
        config = json.loads(manage.configure_resource_storage(self.source, self.state).read_text())
        volumes = config["services"]["duckdb-connector"]["volumes"]
        writer, = [v for v in volumes if not v.get("read_only")]
        self.assertEqual(writer["target"], "/databases/project")
        return Path(writer["source"]) / "project.duckdb"

    def test_projects_and_atomic_deployment(self):
        db = self.database()
        other = manage.bind_instance(self.source, self.root / "other", "other", "beta")
        (other / "compiled").mkdir()
        (other / "compiled/resources.json").write_bytes((self.state / "compiled/resources.json").read_bytes())
        self.assertNotEqual(db, manage.project_database(manage.resource_data_roots(self.source, other)))
        db.write_bytes(b"old")
        calls = []
        def build(args, environment):
            with (db.parent / ".lock").open() as second:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(second, fcntl.LOCK_SH | fcntl.LOCK_NB)
            self.assertEqual(db.read_bytes(), b"old")
            work = Path(next(a.split(":")[0] for a in args if a.endswith(":/resource:ro")))
            owner = json.loads((work / "mounts.json").read_text())["ownerSchema"]
            staged = Path(next(a[:-4] for a in args if a.endswith(":/db"))) / db.name
            (staged.parent / ".validated").write_text("dbt-build:" + owner)
            calls.append(staged.read_bytes())
            staged.write_bytes(staged.read_bytes() + b"+")
            if len(calls) == 2:
                raise RuntimeError("beta")
        with patch.object(manage, "run", side_effect=build):
            with self.assertRaisesRegex(RuntimeError, "beta"):
                manage.deploy_duckdb(self.source, self.state, {}, {})
            self.assertEqual(db.read_bytes(), b"old")
            manage.deploy_duckdb(self.source, self.state, {}, {})
        self.assertEqual(calls, [b"old", b"old+", b"old", b"old+"])
        self.assertEqual(db.read_bytes(), b"old++")

    def test_cutover_interruption_retry_and_rollback(self):
        db = self.database()
        old = self.roots["alpha"] / "duckdb/old.duckdb"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"original")
        with self.assertRaisesRegex(ValueError, "migrat"):
            manage.deploy_duckdb(self.source, self.state, {}, {})
        def build(args, environment):
            work = Path(next(a.split(":")[0] for a in args if a.endswith(":/resource:ro")))
            owner = json.loads((work / "mounts.json").read_text())["ownerSchema"]
            staged = Path(next(a[:-4] for a in args if a.endswith(":/db"))) / db.name
            (staged.parent / ".validated").write_text("dbt-build:" + owner)
            staged.write_bytes(b"combined")
        with patch.object(manage, "run", side_effect=build):
            import os
            replace = os.replace
            def interrupt(src, dst):
                if dst == db:
                    raise InterruptedError()
                replace(src, dst)
            with patch.object(manage.os, "replace", side_effect=interrupt), self.assertRaises(InterruptedError):
                manage.migrate_duckdb(self.source, self.state, {})
            self.assertFalse(db.exists())
            manage.migrate_duckdb(self.source, self.state, {})
            manage.migrate_duckdb(self.source, self.state, {})
            self.assertEqual(db.read_bytes(), b"combined")
            self.assertEqual(old.read_bytes(), b"original")
            manage.migrate_duckdb(self.source, self.state, {}, rollback=True)
            self.assertFalse(db.exists())
            manage.migrate_duckdb(self.source, self.state, {})
            db.write_bytes(b"new writes")
            with self.assertRaisesRegex(ValueError, "changed"):
                manage.migrate_duckdb(self.source, self.state, {}, rollback=True)
            self.assertEqual(db.read_bytes(), b"new writes")
