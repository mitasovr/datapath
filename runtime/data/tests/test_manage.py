from pathlib import Path
import json
import sqlite3
import subprocess
from contextlib import closing
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import manage


class ActivationTest(unittest.TestCase):
    def test_project_start_and_candidate_are_retired(self):
        self.assertFalse(hasattr(manage, "promote_runtime"))
        with patch.object(manage, "compile_resources") as compile_old, patch.object(manage, "stop_resource_events") as stop:
            with self.assertRaises(ValueError):
                manage.start_runtime(Path("project"), Path("state"), "test")
            compile_old.assert_not_called()
            stop.assert_not_called()

    def test_failed_activation_restores_wal_and_removes_new_database(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work).resolve()
            original = folder / "first.sqlite"
            created = folder / "second.sqlite"
            state = folder / ".runtime/test"
            (state / "compiled").mkdir(parents=True)
            (state / "instance.json").write_text(json.dumps({"source": str(folder / "old")}))
            candidate = state / "next"
            roots = {}
            for name in ("first", "second"):
                dbt = candidate / "dbt" / name
                dbt.mkdir(parents=True)
                (dbt / "storage.json").write_text(json.dumps({"path": name + ".sqlite"}))
                roots[name] = folder

            def start(source, destination, name, **options):
                self.assertEqual(destination, state)
                if source == folder / "new":
                    with closing(sqlite3.connect(original)) as db, db:
                        db.execute("DELETE FROM evidence")
                    created.touch()
                    Path(str(created) + "-journal").touch()
                    raise RuntimeError("failed startup")

            with closing(sqlite3.connect(original)) as wal:
                wal.execute("pragma journal_mode=WAL")
                wal.execute("CREATE TABLE evidence (id INTEGER)")
                wal.execute("INSERT INTO evidence VALUES (7)")
                wal.commit()
                with patch.object(manage, "start_runtime", side_effect=start) as launch, \
                        patch.object(manage, "stop_runtime"), self.assertRaisesRegex(RuntimeError, "failed startup"):
                    with manage.activate_application(state, folder / "new", candidate, roots):
                        pass
                self.assertEqual([call.args[0] for call in launch.call_args_list], [folder / "new", folder / "old"])
                self.assertEqual(wal.execute("SELECT id FROM evidence").fetchall(), [(7,)])
                self.assertFalse(created.exists())
                self.assertFalse(Path(str(created) + "-journal").exists())


class RuntimeConfigurationTest(unittest.TestCase):
    def test_offline_compile_without_instance(self):
        project = SCRIPTS.parents[2] / "examples/basic/.datapath"
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary)
            result = subprocess.run(
                [sys.executable, SCRIPTS / "manage.py", "compile", "--project", project, "--state", state],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            frontend = state / "compiled/frontend"
            self.assertTrue((frontend / "index.json").is_file())
            self.assertTrue((frontend / "resources/hacker_news.json").is_file())
            self.assertFalse((state / "runtime.env").exists())

    def test_offline_compile_cannot_replace_instance_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            (Path(temporary) / "instance.json").write_text("{}")
            with patch.object(sys, "argv", ["manage.py", "compile", "--project", ".", "--state", temporary]), \
                    patch.object(manage, "compile_resources") as compile_project, \
                    patch("argparse.ArgumentParser.error", side_effect=SystemExit(2)) as error:
                with self.assertRaises(SystemExit):
                    manage.main()
                self.assertIn("Cannot overwrite a runtime instance", error.call_args.args[0])
                compile_project.assert_not_called()

    def test_runtime_commands_still_require_an_instance(self):
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(manage, "runtime_context", side_effect=AssertionError("Unexpected runtime access")), \
                patch.object(manage, "probe_gateway", side_effect=AssertionError("Unexpected gateway request")):
            for action in ("start", "stop", "status", "logs", "config-port", "migrate-duckdb", "rollback-duckdb"):
                with self.subTest(action=action), patch.object(
                    sys, "argv", ["manage.py", action, "--state", temporary]
                ), patch("argparse.ArgumentParser.error", side_effect=SystemExit(2)) as error:
                    with self.assertRaises(SystemExit):
                        manage.main()
                    self.assertIn("--instance", error.call_args.args[0])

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
    def state(self, directory):
        state = Path(directory) / ".runtime/test"
        state.mkdir(parents=True)
        (state / "instance.json").write_text(json.dumps({"instance":"test"}))
        (state / "runtime.env").write_text("DATAPATH_GRAPHQL_PORT=43281\n")
        return state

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
                Path("resource"), self.state(temporary), "test",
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
                    state = self.state(temporary)
                    manage.start_runtime(
                        Path("resource"), state, "test",
                        prepare_images=action,
                    )

                image_command = next(call for call in calls if action in call)
                self.assertEqual(
                    image_command[image_command.index(action):],
                    [action, *manage.LOCAL_IMAGE_SERVICES],
                )


class RuntimeSmokeTest(unittest.TestCase):
    def test_gateway_path_used_for_probes_and_compose(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env_file = root / "runtime.env"
            env_file.write_text("DATAPATH_GRAPHQL_PORT=43281\nDATAPATH_BASE_PATH=/org/app\n")
            frontend = root / "compiled/frontend"
            frontend.mkdir(parents=True)
            (frontend / "index.json").write_text('{"resources":[]}')
            with patch.object(manage, "urlopen") as request:
                request.return_value.__enter__.return_value.read.return_value = b'{"data":{"__typename":"Query"}}'
                manage.smoke_test(env_file, root / "compiled")
                self.assertEqual(request.call_args.args[0].full_url, "http://127.0.0.1:43281/org/app/graphql")
            with patch.dict(manage.os.environ, DATAPATH_BASE_PATH="/other", DATAPATH_GRAPHQL_PORT="9999"):
                _, environment, _ = manage.runtime_context(root, "example")
                self.assertEqual(environment["DATAPATH_BASE_PATH"], "/org/app")
                self.assertEqual(environment["DATAPATH_GRAPHQL_PORT"], "43281")

    def test_unsafe_mounts_never_reach_gateway_configuration(self):
        for path in ("//", "/../root", "/a//b", "/a/.", "/x%2fy", "/a?b", "a", "/x;return 200", "/a\n"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                manage.normalize_base_path(path)
        self.assertEqual(manage.normalize_base_path("/a/b/"), "/a/b")
        self.assertEqual(manage.normalize_base_path("/"), "")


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
