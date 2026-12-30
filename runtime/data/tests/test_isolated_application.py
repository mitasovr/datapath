"""A runtime snapshot belongs exclusively to the selected package."""

import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

RUNTIME = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RUNTIME / "data/scripts"))
import compile_resources
import manage

BASIC = RUNTIME.parent / "examples/basic"


def read(path):
    return json.loads(path.read_text())


class BasicResourcesTest(unittest.TestCase):
    def test_independent_roots(self):
        from runtime.cli.validation import validate_application

        self.assertFalse((BASIC / "project.json").exists())
        roots = sorted(path.parent for path in BASIC.glob("*/index.json"))
        self.assertEqual({root.name for root in roots}, {
            "codex", "hacker_news", "main", "personal_budget", "react_demo",
            "table_browser", "tasktracker", "tic_tac_toe", "todolist", "uploader",
        })
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            store = workspace / "store"
            store.mkdir()
            missing, _ = validate_application(BASIC / "personal_budget", store)
            self.assertTrue(any("Missing dependency: uploader" in d.message for d in missing.diagnostics))
            for root in roots:
                version = read(root / "index.json")["version"]
                directory = store / root.name
                directory.mkdir()
                (directory / version).symlink_to(root, target_is_directory=True)
            for root in roots:
                with self.subTest(root=root.name):
                    report, name = validate_application(root, store)
                    self.assertEqual(report.errors, 0, report.diagnostics)
                    self.assertEqual(name, root.name)
                    output = workspace / "compiled" / name
                    compile_resources.compile_application(root, output, name, "test", store)
                    expected = ["uploader", name] if name == "personal_budget" else [name]
                    self.assertEqual([r["id"] for r in read(output / "resources.json")], expected)
                    frontend = output / "frontend"
                    index = read(frontend / "index.json")
                    self.assertEqual(index["defaultResource"], name)
                    entries = index["resources"]
                    self.assertCountEqual([entry["id"] for entry in entries], expected)
                    self.assertEqual({e["id"]: e["prefix"] for e in entries if "prefix" in e}, {name: ""})
                    for entry in entries:
                        self.assertNotIn("workerQueryFields", read(frontend / entry["file"]))
                    self.assertFalse((output / "runtime.env").exists())


class IsolatedApplicationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.output = self.root / "compiled"

    def compile(self, source, resource_id):
        compile_resources.compile_application(source, self.output, resource_id, "test")

    def test_only_one_owner_across_frontend_sqlite_duckdb_and_graphql(self):
        for name in ("hacker_news", "tasktracker", "table_browser", "main"):
            with self.subTest(root=name):
                self.compile(BASIC / name, name)
                front = self.output / "frontend"
                self.assertFalse((front / "root-redirect.conf").exists())
                self.assertEqual([r["id"] for r in read(self.output / "resources.json")], [name])
                index = read(front / "index.json")
                entry, = index["resources"]
                self.assertEqual(index["defaultResource"], name)
                self.assertEqual(entry["id"], name)
                self.assertFalse(entry.get("prefix"))
                self.assertNotIn("workerQueryFields", read(front / entry["file"]))
                self.assertEqual(len(list((front / "snapshots").iterdir())), 1)
                self.assertTrue(all(v["id"] == name for v in index["graphqlResources"].values()))
                self.assertEqual((self.output / "duckdb").exists(), name == "hacker_news")
                self.assertLessEqual(set(read(self.output / "form-api/sqlite-collections.json")), {name})
                self.assertEqual(set(read(self.output / "form-api/data-types.json")),
                                 {t["type"] for t in read(BASIC / name / "index.json").get("dataTypes", [])})

    def test_storage_snapshot_uses_the_checked_manifest(self):
        source = self.root / "source"
        shutil.copytree(BASIC / "tasktracker", source)
        emit = compile_resources.emit_compiled
        def change_manifest(*args, **kwargs):
            emit(*args, **kwargs)
            (source / "index.json").write_text(json.dumps({"id": "other"}))
        with patch.object(compile_resources, "emit_compiled", side_effect=change_manifest):
            self.compile(source, "tasktracker")
        self.assertTrue((self.output / "dbt/tasktracker/storage.json").exists())

    def test_no_default_storage_in_compose(self):
        compose = (RUNTIME / "data/compose.yaml").read_text()
        self.assertNotIn("DATAPATH_STATE_DIR:-", compose)
        self.assertIn("DATAPATH_STATE_DIR:?", compose)

    def test_no_external_or_shared_instance_state(self):
        package = BASIC / "tasktracker"
        with self.assertRaises(ValueError):
            manage.check_instance_directory(package, package / "data", "local", "tasktracker")
        with self.assertRaises(ValueError):
            manage.check_instance_directory(package, BASIC, "local", "tasktracker")
        for marker in ("runtime.env", "project-binding.json", "project.json", "other.sqlite"):
            other = self.root / marker
            other.touch()
            with self.assertRaises(ValueError):
                manage.check_instance_directory(package, self.root, "local", "tasktracker")
            other.unlink()
        self.assertFalse(any(self.root.iterdir()))

    def test_same_id_survives_switching_but_state_cannot_be_shared(self):
        package = BASIC / "tasktracker"
        directory = self.root / "installation"
        state = manage.bind_instance(package, directory, "local", "tasktracker")
        manage.check_instance_directory(package, directory, "local", "tasktracker")
        manage.bind_instance(BASIC / "todolist", directory, "local", "todolist")
        self.assertEqual(read(state / "instance.json")["resource"], "todolist")
        with self.assertRaises(ValueError):
            manage.bind_instance(package, directory / "todolist/nested", "other", "tasktracker")
        (state / "compiled").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            manage.check_instance_directory(package, directory, "local", "tasktracker")

    def test_private_storage_excludes_state_and_other_instances(self):
        for name in ("tasktracker", "hacker_news"):
            source = BASIC / name
            directory = self.root / name
            state = manage.bind_instance(source, directory, name, name)
            self.output = state / "compiled"
            self.compile(source, name)
            roots = manage.resource_data_roots(source, state)
            self.assertEqual(set(roots), {name, "@project"})
            self.assertEqual(roots[name], directory / name)
            override = read(manage.configure_resource_storage(source, state))
            for service in override["services"].values():
                for mount in service.get("volumes", []):
                    path = Path(mount["source"])
                    self.assertTrue(path.is_relative_to(directory))
                    self.assertFalse(state.is_relative_to(path))
                    if path.is_relative_to(state):
                        self.assertTrue(mount["read_only"])
            if name == "tasktracker":
                database = manage.storage_databases(self.output, roots)[name]
                self.assertEqual(database.path, directory / "tasktracker/project-tasks.sqlite")
            else:
                self.assertTrue(manage.project_database(roots).is_relative_to(directory))

    def test_removed_source_never_falls_back_to_project_data_or_overrides(self):
        name = "main"
        source = self.root / "source"
        shutil.copytree(BASIC / name, source)
        (source / "project.json").write_text(json.dumps({"id":"other","resources":[]}))
        directory = self.root / "installation"
        state = manage.bind_instance(source, directory, "test", name)
        self.output = state / "compiled"
        self.compile(source, name)
        with self.assertRaises(ValueError):
            manage.configure_resource_storage(source, state, {"peer": self.root / "foreign"})
        (source / "index.json").unlink()
        with self.assertRaises(ValueError):
            manage.resource_data_roots(source, state)
        self.assertFalse((self.root / "foreign").exists())

    def test_rejects_storage_aliases(self):
        name = "tasktracker"
        state = manage.bind_instance(BASIC / name, self.root, name, name)
        self.output = state / "compiled"
        self.compile(BASIC / name, name)
        other = self.root / "foreign"
        other.mkdir()
        (self.root / name).symlink_to(other, target_is_directory=True)
        with self.assertRaises(ValueError):
            manage.configure_resource_storage(BASIC / name, state)
        self.assertFalse((state / "storage.compose.json").exists())
        self.assertFalse(list(other.iterdir()))

    def test_no_ui_no_project_no_peer(self):
        source = self.root / "resource"
        source.mkdir()
        (source / "index.json").write_text(json.dumps({
            "manifestVersion": 1, "id": "shell", "version": "1.0.0",
        }))
        self.compile(source, "shell")
        self.assertNotIn("ui", read(self.output / "frontend/resources/shell.json"))

    def test_rejects_replaced_identity_and_attachments_before_emitting_anything(self):
        for source, name in ((BASIC / "personal_budget", "personal_budget"), (BASIC / "main", "other")):
            with self.subTest(resource=name), self.assertRaises(ValueError):
                self.compile(source, name)
            self.assertFalse(self.output.exists())

    def test_rejects_foreign_data_connector_even_without_an_attachment(self):
        source = self.root / "source"
        shutil.copytree(BASIC / "tasktracker", source)
        path = source / read(source / "index.json")["hasura"]
        graph = read(path)
        link = next(item for item in graph["objects"] if item["kind"] == "DataConnectorLink")
        link["definition"]["url"]["singleUrl"]["value"] = "http://sqlite-connector:3000/ndc/other"
        path.write_text(json.dumps(graph))
        with self.assertRaisesRegex(ValueError, "connector"):
            self.compile(source, "tasktracker")
        self.assertFalse(self.output.exists())

    def test_manifest_cannot_be_a_link_to_another_package(self):
        source = self.root / "source"
        source.mkdir()
        (source / "index.json").symlink_to(BASIC / "main/index.json")
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            self.compile(source, "main")
        self.assertFalse(self.output.exists())

    def test_dbt_cannot_follow_a_link_to_another_package(self):
        folder = self.root / "safe"
        folder.mkdir()
        (folder / "index.json").write_text(json.dumps({
            "manifestVersion": 1, "id": "safe", "version": "1.0.0",
            "storage": {"driver":"sqlite", "path":"safe.sqlite"},
        }))
        (folder / "dbt").mkdir()
        (folder / "dbt/dbt_project.yml").write_text("name: safe")
        (folder / "dbt/models").symlink_to(BASIC / "tasktracker/dbt/models", target_is_directory=True)
        with self.assertRaises(ValueError):
            self.compile(folder, "safe")
        self.assertFalse(self.output.exists())
