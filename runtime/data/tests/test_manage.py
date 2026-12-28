from pathlib import Path
import json
import sqlite3
from contextlib import closing
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import manage


class PromoteRuntimeTest(unittest.TestCase):
    def create_active_state(self, root: Path) -> Path:
        state = root / "instance"
        for name in ("compiled", "engine"):
            directory = state / name
            directory.mkdir(parents=True)
            (directory / "value.txt").write_text("previous")
        return state

    def candidate_side_effect(self, state: Path):
        for name in ("compiled", "engine"):
            directory = state / name
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "value.txt").write_text("candidate")

    def test_promotes_a_validated_candidate(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = self.create_active_state(Path(temporary))
            (state / "compiled/.compile-cache.json").write_text('{"version": 1}')
            cache_was_seeded = False

            def start_runtime(_project, target, _instance, **_kwargs):
                nonlocal cache_was_seeded
                if target != state:
                    cache_was_seeded = (
                        target / "compiled/.compile-cache.json"
                    ).read_text() == '{"version": 1}'
                    self.candidate_side_effect(target)

            with patch.object(manage, "compile_resources"), \
                    patch.object(manage, "resource_data_roots", return_value={}), \
                    patch.object(manage, "start_runtime", side_effect=start_runtime), \
                    patch.object(manage, "stop_runtime"), \
                    patch.object(manage, "available_port", return_value=43281):
                manage.promote_runtime(Path("project"), state, "test")

            for name in ("compiled", "engine"):
                self.assertEqual((state / name / "value.txt").read_text(), "candidate")
            self.assertTrue(cache_was_seeded)
            self.assertFalse((state / ".promotion-backup").exists())

    def test_restores_previous_runtime_when_active_start_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = self.create_active_state(Path(temporary))
            active_starts = 0

            def start_runtime(_project, target, _instance, **_kwargs):
                nonlocal active_starts
                if target != state:
                    self.candidate_side_effect(target)
                    return
                active_starts += 1
                if active_starts == 1:
                    raise RuntimeError("new runtime failed")

            with patch.object(manage, "compile_resources"), \
                    patch.object(manage, "resource_data_roots", return_value={}), \
                    patch.object(manage, "start_runtime", side_effect=start_runtime), \
                    patch.object(manage, "stop_runtime"), \
                    patch.object(manage, "available_port", return_value=43281):
                with self.assertRaisesRegex(RuntimeError, "previous runtime was restored"):
                    manage.promote_runtime(Path("project"), state, "test")

            for name in ("compiled", "engine"):
                self.assertEqual((state / name / "value.txt").read_text(), "previous")
            self.assertEqual(active_starts, 2)


    def test_candidate_isolates_all_storage_and_failed_promotion_restores_databases(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state = self.create_active_state(root)
            project = root / "project"
            project.mkdir()
            (project / "project.json").write_text(json.dumps({
                "id": "test",
                "resources": [
                    {"path": "resources/" + resource_id, "data": {"path": str(root / resource_id)}}
                    for resource_id in ("banking", "tasks", "new_resource")
                ],
            }))
            paths = {
                "banking": "banking.sqlite",
                "tasks": "duckdb/tasks.duckdb",
                "new_resource": "new.sqlite",
            }

            def write_storage_snapshots(compiled, resource_ids):
                for resource_id in resource_ids:
                    path = paths[resource_id]
                    storage = {"driver": "sqlite", "path": path}
                    snapshot = compiled / "dbt" / resource_id / "storage.json"
                    snapshot.parent.mkdir(parents=True)
                    snapshot.write_text(json.dumps(storage))
                    resource = project / "resources" / resource_id
                    resource.mkdir(parents=True, exist_ok=True)
                    (resource / "index.json").write_text(json.dumps({
                        "id": resource_id, "storage": storage,
                    }))

            existing = ("banking", "tasks")
            write_storage_snapshots(state / "compiled", existing)
            databases = {name: root / name / path for name, path in paths.items()}

            def write(path, value):
                path.parent.mkdir(parents=True, exist_ok=True)
                with closing(sqlite3.connect(path)) as db:
                    db.executescript("CREATE TABLE IF NOT EXISTS marker(value); DELETE FROM marker;")
                    db.execute("INSERT INTO marker VALUES (?)", (value,))
                    db.commit()

            def read(path):
                with closing(sqlite3.connect(path)) as db:
                    return db.execute("SELECT value FROM marker").fetchone()[0]

            for name in existing:
                write(databases[name], f"original {name}")

            def compile_resources(_project, compiled):
                write_storage_snapshots(compiled, paths)

            # A SQLite filename may look exactly like a managed DuckDB path.
            # Keep committed data in the WAL through the backup and rollback.
            wal = sqlite3.connect(databases["tasks"])
            self.addCleanup(wal.close)
            self.assertEqual(wal.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            wal.execute("UPDATE marker SET value = 'in WAL'")
            wal.commit()
            expected = {"tasks": "in WAL", "banking": "original banking"}
            checked_candidate = False
            checked_rollback = False

            def start_runtime(_project, target, _instance, **kwargs):
                nonlocal checked_candidate, checked_rollback
                if target != state:
                    self.candidate_side_effect(target)
                    overrides = kwargs["storage_overrides"]
                    self.assertEqual(overrides.keys(), paths.keys())
                    for name, path in paths.items():
                        isolated = overrides[name] / path
                        if name in existing:
                            self.assertEqual(read(isolated), expected[name])
                        else:
                            self.assertFalse(isolated.exists())
                        write(isolated, "candidate")
                    for name in existing:
                        self.assertEqual(read(databases[name]), expected[name])
                    self.assertFalse(databases["new_resource"].exists())
                    checked_candidate = True
                elif (state / "compiled/value.txt").read_text() == "candidate":
                    for database in databases.values():
                        write(database, "failed active start")
                    new_db_journal.touch()
                    raise RuntimeError("candidate failed after migration")
                else:
                    for name in existing:
                        self.assertEqual(read(databases[name]), expected[name])
                    self.assertFalse(databases["new_resource"].exists())
                    self.assertFalse(new_db_journal.exists())
                    checked_rollback = True

            new_db = databases["new_resource"]
            new_db_journal = new_db.with_name(new_db.name + "-journal")
            with patch.object(manage, "compile_resources", side_effect=compile_resources), \
                    patch.object(manage, "start_runtime", side_effect=start_runtime), \
                    patch.object(manage, "stop_runtime"), \
                    patch.object(manage, "available_port", return_value=43281):
                with self.assertRaisesRegex(RuntimeError, "previous runtime was restored"):
                    manage.promote_runtime(project, state, "test")

            self.assertTrue(checked_candidate)
            self.assertTrue(checked_rollback)


class RuntimeConfigurationTest(unittest.TestCase):
    def write_resource(self, project: Path, resource_id: str):
        resource = project / "resources" / resource_id
        resource.mkdir(parents=True)
        (resource / "index.json").write_text(json.dumps({
            "manifestVersion": 1, "version": "0.1.0",
            "id": resource_id,
            "entrypoint": {"interface": "main"},
            "interfaces": [{"id": "main", "file": "ui.json"}],
            "queries": [],

        }))
        (resource / "ui.json").write_text(json.dumps({"script":"app.js"}))
        (resource / "app.js").write_text("run()")

    def test_resource_data_roots_follow_override_project_and_system_precedence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "repository/.datapath"
            self.write_resource(project, "main")
            self.write_resource(project, "reports")
            (project / "project.json").write_text(json.dumps({
                "version": 1,
                "id": "analytics",
                "defaultResource": "main",
                "data": {"path": "../shared-data"},
                "resources": [
                    {"path": "resources/main", "prefix": "main"},
                    {
                        "path": "resources/reports",
                        "prefix": "reports",
                        "data": {"path": str(root / "reports-data")},
                    },
                ],
            }))
            state = root / "app/instances/debug"

            roots = manage.resource_data_roots(project, state)

            self.assertEqual(roots["main"], (project / "../shared-data/main").resolve())
            self.assertEqual(roots["reports"], (root / "reports-data").resolve())

            manifest = json.loads((project / "project.json").read_text())
            manifest.pop("data")
            manifest["resources"][1].pop("data")
            (project / "project.json").write_text(json.dumps(manifest))
            roots = manage.resource_data_roots(project, state)
            self.assertEqual(
                roots["main"],
                (root / "app/projects/analytics/data/main").resolve(),
            )

    def test_writes_resource_bind_mounts_for_both_storage_services(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "repository/.datapath"
            self.write_resource(project, "main")
            (project / "project.json").write_text(json.dumps({
                "version": 1,
                "id": "analytics",
                "defaultResource": "main",
                "resources": [{"path": "resources/main", "prefix": "main"}],
            }))
            state = root / "app/instances/debug"

            override = manage.configure_resource_storage(project, state)
            value = json.loads(override.read_text())

            expected = {
                "type": "bind",
                "source": str((root / "app/projects/analytics/data/main").resolve()),
                "target": "/data/main",
            }
            self.assertIn(expected, value["services"]["form-api"]["volumes"])
            self.assertIn(expected, value["services"]["sqlite-connector"]["volumes"])

    def test_new_runtime_environment_uses_an_available_port(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(
            manage, "available_port", return_value=43281
        ):
            state = Path(temporary) / "state"
            env_file = state / "runtime.env"

            manage.ensure_environment(state, env_file)

            self.assertEqual(
                manage.environment_values(env_file)["DATAPATH_GRAPHQL_PORT"],
                "43281",
            )

    def test_new_runtime_skips_ports_already_assigned_to_sibling_instances(self):
        with tempfile.TemporaryDirectory() as temporary:
            instances = Path(temporary) / "instances"
            first = instances / "first"
            first.mkdir(parents=True)
            (first / "runtime.env").write_text("DATAPATH_GRAPHQL_PORT=43281\n")
            second = instances / "second"

            with patch.object(manage, "available_port", side_effect=[43281, 43282]):
                manage.ensure_environment(second, second / "runtime.env")

            self.assertEqual(
                manage.environment_values(second / "runtime.env")["DATAPATH_GRAPHQL_PORT"],
                "43282",
            )

    def test_configure_port_changes_only_port(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(
            manage, "available_port", return_value=43280
        ), patch.object(manage, "port_available", return_value=True):
            state = Path(temporary) / "state"
            env_file = state / "runtime.env"
            manage.ensure_environment(state, env_file)
            self.assertEqual(set(manage.environment_values(env_file)), {"DATAPATH_GRAPHQL_PORT"})

            manage.configure_port(state, 43281)
            after = manage.environment_values(env_file)

            self.assertEqual(after["DATAPATH_GRAPHQL_PORT"], "43281")

    def test_configure_port_rejects_a_published_port_conflict(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary) / "state"
            env_file = state / "runtime.env"
            with patch.object(manage, "available_port", return_value=43281):
                manage.ensure_environment(state, env_file)

            with patch.object(manage, "port_available", return_value=False):
                with self.assertRaisesRegex(ValueError, "already in use"):
                    manage.configure_port(state, 43282)

            self.assertEqual(
                manage.environment_values(env_file)["DATAPATH_GRAPHQL_PORT"],
                "43281",
            )

    def test_rejects_invalid_ports(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary) / "state"
            for port in (0, 65536):
                with self.assertRaisesRegex(ValueError, "between 1 and 65535"):
                    manage.configure_port(state, port)


class RuntimeImageTest(unittest.TestCase):
    def test_default_start_does_not_build_or_pull_images(self):
        calls = []

        def record_run(arguments, **_kwargs):
            calls.append(arguments)

        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(manage, "run", side_effect=record_run), \
                patch.object(manage, "configure_resource_storage"), \
                patch.object(manage, "build_metadata"), \
                patch.object(manage, "smoke_test"), \
                patch.object(manage, "available_port", return_value=43281):
            manage.start_runtime(
                Path("project"), Path(temporary) / "state", "test",
                compile=False,
            )

        self.assertFalse(any("build" in call for call in calls), calls)
        self.assertFalse(any("pull" in call for call in calls), calls)

    def test_local_services_include_sqlite_connector_for_build_and_pull(self):
        self.assertCountEqual(manage.LOCAL_IMAGE_SERVICES, ["form-api", "sqlite-connector", "gateway"])
        self.assertCountEqual(manage.EXPECTED_RUNTIME_SERVICES, [*manage.LOCAL_IMAGE_SERVICES, "engine"])

        for action in ("build", "pull"):
            with self.subTest(action=action):
                calls = []

                def record_run(arguments, **_kwargs):
                    calls.append(arguments)

                with tempfile.TemporaryDirectory() as temporary, \
                        patch.object(manage, "run", side_effect=record_run), \
                        patch.object(manage, "configure_resource_storage"), \
                        patch.object(manage, "build_metadata"), \
                        patch.object(manage, "smoke_test"), \
                        patch.object(manage, "available_port", return_value=43281):
                    state = Path(temporary) / "state"
                    manage.start_runtime(
                        Path("project"), state, "test", compile=False,
                        prepare_images=action,
                    )

                image_command = next(call for call in calls if action in call)
                self.assertEqual(
                    image_command[image_command.index(action):],
                    [action, *manage.LOCAL_IMAGE_SERVICES],
                )


class RuntimeSmokeTest(unittest.TestCase):
    def test_executes_every_compiled_graphql_operation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env_file = root / "runtime.env"
            env_file.write_text("DATAPATH_GRAPHQL_PORT=43281\n")
            frontend = root / "compiled/frontend"
            resources = frontend / "resources"
            resources.mkdir(parents=True)
            (frontend / "index.json").write_text(
                '{"resources":[{"id":"todos","file":"resources/todos.json"}]}'
            )
            (resources / "todos.json").write_text(
                '{"queries":{"entries":{"document":"query Entries { entries }"}}}'
            )
            queries = []

            def graphql_request(_port, query):
                queries.append(query)
                if query == "query { __typename }":
                    return {"data": {"__typename": "Query"}}
                return {"data": {"entries": []}}

            with patch.object(manage, "graphql_request", side_effect=graphql_request):
                manage.smoke_test(env_file, root / "compiled")

            self.assertEqual(
                queries,
                ["query { __typename }", "query Entries { entries }"],
            )

    def test_retries_a_transient_internal_error_for_compiled_queries(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env_file = root / "runtime.env"
            env_file.write_text("DATAPATH_GRAPHQL_PORT=43281\n")
            resources = root / "compiled/frontend/resources"
            resources.mkdir(parents=True)
            (root / "compiled/frontend/index.json").write_text(
                '{"resources":[{"id":"main","file":"resources/main.json"}]}'
            )
            query = "query ProjectEntries { main__example__entries { uuid } }"
            (resources / "main.json").write_text(json.dumps({
                "queries": {"entries": {
                    "document": query,
                    "smokeVariables": {"limit": 1},
                }},
            }))
            attempts = 0
            received_variables = []

            def graphql_request(_port, document, variables=None):
                nonlocal attempts
                if document == "query { __typename }":
                    return {"data": {"__typename": "Query"}}
                attempts += 1
                received_variables.append(variables)
                if attempts == 1:
                    return {
                        "data": None,
                        "errors": [{"message": "internal error"}],
                    }
                return {"data": {"main__example__entries": []}}

            with patch.object(
                manage, "graphql_request", side_effect=graphql_request
            ), patch.object(manage.time, "sleep") as sleep:
                manage.smoke_test(env_file, root / "compiled")

            self.assertEqual(attempts, 2)
            self.assertEqual(received_variables, [{"limit": 1}, {"limit": 1}])
            sleep.assert_called_once_with(2)

    def test_does_not_retry_a_non_transient_compiled_query_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env_file = root / "runtime.env"
            env_file.write_text("DATAPATH_GRAPHQL_PORT=43281\n")
            resources = root / "compiled/frontend/resources"
            resources.mkdir(parents=True)
            (root / "compiled/frontend/index.json").write_text(
                '{"resources":[{"id":"main","file":"resources/main.json"}]}'
            )
            (resources / "main.json").write_text(
                '{"queries":{"broken":{"document":"query Broken { missing }"}}}'
            )

            def graphql_request(_port, document):
                if document == "query { __typename }":
                    return {"data": {"__typename": "Query"}}
                return {"errors": [{"message": "field missing not found"}]}

            with patch.object(
                manage, "graphql_request", side_effect=graphql_request
            ), patch.object(manage.time, "sleep") as sleep:
                with self.assertRaisesRegex(RuntimeError, "field missing not found"):
                    manage.smoke_test(env_file, root / "compiled")

            sleep.assert_not_called()



class DuckdbMountTest(unittest.TestCase):
    def test_setup_owns_private_state_beside_database(self):
        with tempfile.TemporaryDirectory() as work:
            state = Path(work) / "runtime"
            registry = state / "compiled/duckdb"
            registry.mkdir(parents=True)
            spec = {"storage":{"driver":"duckdb", "path":"project.duckdb"},
                    "managed":True, "rest":{"one":{"schema":"hn"}}}
            (registry / "news.json").write_text(json.dumps(spec))
            root = Path(work) / "news"
            grants = root / "rest-connections"
            roots = {"@project":Path(work) / "shared","news":root,"other":Path(work) / "other"}
            with patch.object(manage, "resource_data_roots", return_value=roots):
                services = json.loads(manage.configure_resource_storage(Path("."),state).read_text())["services"]
                service = services["rest-setup"]
                self.assertNotIn("DATAPATH_GRAPHQL_PORT", service.get("environment", {}))
                self.assertEqual(service["networks"], ["ingress"])
                self.assertNotIn("ports", service)
                self.assertEqual(grants.stat().st_mode & 0o777, 0o700)
                mounts = {name: m for name,s in services.items() for m in s.get("volumes",[])
                          if m["source"] == str(grants)}
                self.assertEqual(set(mounts), {"duckdb-connector","rest-setup"})
                self.assertTrue(mounts["duckdb-connector"]["read_only"])
                self.assertFalse(mounts["rest-setup"].get("read_only"))
                self.assertEqual({m["target"] for m in service["volumes"]},{"/grants/news","/registry"})
                roots["other"] = grants / "nested"
                with self.assertRaises(ValueError):
                    manage.configure_resource_storage(Path("."),state)
                roots.pop("other")
                grants.rmdir()
                grants.symlink_to(root / "duckdb")
                with self.assertRaises(ValueError):
                    manage.configure_resource_storage(Path("."),state)

    def test_retired_rest_directory_is_never_mounted_in_sqlite(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work) / "data"
            (root / "rest-connections").mkdir(parents=True)
            with patch.object(manage, "resource_data_roots", return_value={"news":root}), self.assertRaises(ValueError):
                manage.configure_resource_storage(Path("."), Path(work) / "state")

    def test_external_resource_must_not_own_setup_files(self):
        with tempfile.TemporaryDirectory() as work:
            base = Path(work)
            project = base / "project"
            project.mkdir()
            (project / "project.json").write_text(json.dumps({"resources":[{"path":"../external"}]}))
            registry = base / "state/compiled/duckdb"
            registry.mkdir(parents=True)
            spec = {"storage":{"driver":"duckdb", "path":"project.duckdb"},
                    "managed":True, "rest":{"one":{"schema":"hn"}}}
            (registry / "news.json").write_text(json.dumps(spec))
            root = base / "external/data"
            with patch.object(manage, "resource_data_roots", return_value={"news":root}), self.assertRaises(ValueError):
                manage.configure_resource_storage(project, base / "state")
            from runtime.contracts.worker_ui import load_ui
            private = root / "rest-connections"
            private.mkdir(parents=True,exist_ok=True)
            (private / "one.json").write_text("{}")
            with self.assertRaises(ValueError):
                load_ui(root, {"script":"rest-connections/one.json"})

    def test_manifest_not_accepted_in_runtime_registry(self):
        with tempfile.TemporaryDirectory() as work:
            state = Path(work)
            registry = state / "compiled/duckdb"
            registry.mkdir(parents=True)
            news = registry / "news.json"
            news.write_text(json.dumps({"storage": {"driver":"duckdb", "manifest":"rest.yaml"}}))
            with patch.object(manage, "resource_data_roots", return_value={"news":state}), self.assertRaises(ValueError):
                manage.configure_resource_storage(Path("."), state)

    def test_only_duckdb_service_owns_the_directory(self):
        with tempfile.TemporaryDirectory() as work:
            state = Path(work)
            registry = state / "compiled/duckdb"
            registry.mkdir(parents=True)
            storage = {"driver":"duckdb","path":"project.duckdb"}
            (registry / "news.json").write_text(json.dumps({"storage":storage, "managed":True}))
            with patch.object(manage, "resource_data_roots", return_value={"@project":state / "data","news":state / "news"}):
                doc = json.loads(manage.configure_resource_storage(Path("."), state).read_text())
                services = doc["services"]
                self.assertFalse(services["sqlite-connector"]["volumes"])
                token, = services["form-api"]["volumes"]
                writer, service_token = services["duckdb-connector"]["volumes"]
                self.assertEqual(writer["source"], str(state / "data/duckdb"))
                self.assertEqual(writer["target"], "/databases/project")
                self.assertFalse(writer.get("read_only"))
                self.assertEqual(token,service_token)
                self.assertTrue(token["read_only"])
                path = Path(token["source"])
                key = path.read_text()
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertRegex(key, "^[0-9a-f]{64}$")
                manage.configure_resource_storage(Path("."), state)
                self.assertEqual(path.read_text(), key)
                path.chmod(0o644)
                with self.assertRaisesRegex(ValueError, "DuckDB service token"):
                    manage.configure_resource_storage(Path("."), state)
                path.chmod(0o600)
                path.write_text("z" * 64)
                with self.assertRaisesRegex(ValueError, "DuckDB service token"):
                    manage.configure_resource_storage(Path("."), state)
                path.write_text(key)
                self.assertNotIn(key,json.dumps(doc))
                self.assertIn("duckdb-connector",services["form-api"]["depends_on"])
                self.assertEqual(manage.previous_storage_roots(state,{}), {"@project":(state / "data").resolve()})
                self.assertNotIn("/data:/data", (SCRIPTS.parent / "compose.yaml").read_text())
                (state / "data/duckdb/project.duckdb").symlink_to(state / "other")
                with self.assertRaises(ValueError):
                    manage.configure_resource_storage(Path("."), state)

    def test_duckdb_journal_cannot_share_a_sqlite_mount(self):
        with tempfile.TemporaryDirectory() as work:
            state = Path(work)
            registry = state / "compiled/duckdb"
            registry.mkdir(parents=True)
            storage = {"driver":"duckdb", "path":"project.duckdb"}
            (registry / "news.json").write_text(json.dumps({"storage":storage, "managed":True}))
            with patch.object(manage, "resource_data_roots", return_value={"@project":state / "data", "news":state / "news", "other":state / "data"}):
                with self.assertRaises(ValueError):
                    manage.configure_resource_storage(Path("."), state)

    def test_managed_database_backup_uses_closed_file_and_preserves_resource_path(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            registry = root / "compiled/duckdb"
            registry.mkdir(parents=True)
            storage = {"driver":"duckdb", "path":"project.duckdb"}
            (registry / "news.json").write_text(json.dumps({"storage":storage, "managed":True}))
            db = root / "data/duckdb/project.duckdb"
            db.parent.mkdir(parents=True)
            db.write_bytes(b"snapshot")
            databases = manage.storage_databases(registry.parent, {"@project":root / "data","news":root / "news"})
            self.assertEqual(databases["@project"], (Path("duckdb/project.duckdb"), db, "duckdb"))
            manage.backup_database(db, root / "backup", databases["@project"].driver)
            self.assertEqual((root / "backup").read_bytes(), b"snapshot")
            Path(str(db)+".wal").touch()
            with self.assertRaises(ValueError):
                manage.backup_database(db, root / "unsafe", databases["@project"].driver)
            self.assertFalse((root / "unsafe").exists())
            db.write_bytes(b"published")
            snapshots = {db: ("duckdb", root / "backup")}
            published = {db: manage.digest(db)}
            with self.assertRaises(ValueError):
                manage.restore_promotion_databases(snapshots, published)
            self.assertTrue(Path(str(db)+".wal").exists())
            Path(str(db)+".wal").unlink()
            db.write_bytes(b"new commit")
            with self.assertRaisesRegex(ValueError, "changed"):
                manage.restore_promotion_databases(snapshots, published)
            self.assertEqual(db.read_bytes(), b"new commit")
            db.write_bytes(b"published")
            manage.restore_promotion_databases(snapshots, published)
            self.assertEqual(db.read_bytes(), b"snapshot")

    def test_managed_duckdb_without_rest(self):
        with tempfile.TemporaryDirectory() as work:
            state = Path(work).resolve()
            registry = state / "compiled/duckdb"
            registry.mkdir(parents=True)
            storage = {"driver": "duckdb", "path": "project.duckdb"}
            (registry / "notes.json").write_text(json.dumps({"storage": storage, "managed": True, "ownerSchema":"dp_notes","legacyPath":"notes.duckdb"}))
            (state / "compiled/duckdb-dbt/notes/dbt").mkdir(parents=True)
            roots = {"@project":state / "data","notes":state / "notes"}
            def build(args, environment):
                self.assertNotIn("REST_MANIFEST", " ".join(args))
                self.assertIn("none", args)
                db = Path(next(a[:-4] for a in args if a.endswith(":/db"))) / "project.duckdb"
                (db.parent / ".validated").write_text("dp_notes")
                db.write_bytes(b"ok")
            with patch.object(manage, "resource_data_roots", return_value=roots), patch.object(manage, "run", side_effect=build):
                services = json.loads(manage.configure_resource_storage(Path("."), state).read_text())["services"]
                self.assertFalse(services["duckdb-connector"]["volumes"][0].get("read_only"))
                self.assertTrue(all(v["target"].startswith("/run/secrets/") for v in services["form-api"]["volumes"]))
                manage.deploy_duckdb(Path("."), state, {}, {})
                self.assertEqual(manage.storage_databases(registry.parent, roots)["@project"].path.read_bytes(), b"ok")

    def test_duckdb_deploy_publishes_only_a_successful_build(self):
        with tempfile.TemporaryDirectory() as work:
            state = Path(work)
            registry = state / "compiled/duckdb"
            registry.mkdir(parents=True)
            storage = {"driver": "duckdb", "path": "project.duckdb"}
            (registry / "news.json").write_text(json.dumps({"storage": storage, "managed":True, "ownerSchema":"dp_news","legacyPath":"news.duckdb", "rest":{"one":{}}}))
            (state / "compiled/duckdb-dbt/news/dbt").mkdir(parents=True)
            db = state / "data/duckdb/project.duckdb"
            db.parent.mkdir(parents=True)
            db.write_bytes(b"old")

            def build(args, environment):
                self.assertEqual(args[args.index("--network") + 1], "none")
                self.assertIn("--read-only", args)
                self.assertIn("/app/scripts/dbt_storage.py", args)
                self.assertIn("REST_MOUNTS=/resource/mounts.json", args)
                target = Path(next(a[:-4] for a in args if a.endswith(":/db"))) / db.name
                self.assertEqual(target.read_bytes(), b"old")
                (target.parent / ".validated").write_text("dp_news")
                target.write_bytes(b"changed")
                self.assertEqual(db.read_bytes(), b"old")
                if environment.get("fail"):
                    raise RuntimeError("model failed")

            with patch.object(manage, "resource_data_roots", return_value={"@project":state / "data","news":state / "news"}), \
                    patch.object(manage, "run", side_effect=build):
                with self.assertRaisesRegex(RuntimeError, "model failed"):
                    manage.deploy_duckdb(Path("."), state, {}, {"fail": True})
                self.assertEqual(db.read_bytes(), b"old")
                manage.deploy_duckdb(Path("."), state, {}, {})
                self.assertEqual(db.read_bytes(), b"changed")

    def test_only_declared_file_is_mounted_readonly(self):
        with tempfile.TemporaryDirectory() as work:
            state = Path(work)
            registry = state / "compiled/duckdb"
            registry.mkdir(parents=True)
            data = state / "files"
            data.mkdir()
            (data / "test.duckdb").touch()
            (registry / "items.json").write_text(json.dumps({"storage":{"driver":"duckdb","path":"test.duckdb"}}))
            with patch.object(manage, "resource_data_roots", return_value={"items":data}):
                doc = json.loads(manage.configure_resource_storage(Path("."),state).read_text())
            services = doc["services"]
            self.assertEqual(services["duckdb-connector"]["volumes"], [
                {"type":"bind", "source":str(data / "test.duckdb"), "target":"/databases/items.duckdb", "read_only":True}])
            self.assertFalse(services["form-api"]["volumes"])
            self.assertIn("--profile", manage.compose_command(state / "runtime.env", "test"))

    def test_removed_driver_stops_with_its_profile(self):
        with tempfile.TemporaryDirectory() as work, patch.object(manage, "run") as run:
            state = Path(work)
            manage.stop_runtime(state, "fixture")
            self.assertIn("duckdb", run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
