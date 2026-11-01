from pathlib import Path
import json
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
        for name in ("compiled", "connector", "engine"):
            directory = state / name
            directory.mkdir(parents=True)
            (directory / "value.txt").write_text("previous")
        return state

    def candidate_side_effect(self, state: Path):
        for name in ("compiled", "connector", "engine"):
            directory = state / name
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "value.txt").write_text("candidate")

    def test_promotes_a_validated_candidate(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = self.create_active_state(Path(temporary))
            (state / "compiled/.compile-cache.json").write_text('{"version": 1}')
            cache_was_seeded = False

            def start_runtime(_projects, target, _instance, **_kwargs):
                nonlocal cache_was_seeded
                if target != state:
                    cache_was_seeded = (
                        target / "compiled/.compile-cache.json"
                    ).read_text() == '{"version": 1}'
                    self.candidate_side_effect(target)

            with patch.object(manage, "start_runtime", side_effect=start_runtime), \
                    patch.object(manage, "stop_runtime"), \
                    patch.object(manage, "available_port", return_value=43281):
                manage.promote_runtime([Path("project")], state, "test")

            for name in ("compiled", "connector", "engine"):
                self.assertEqual((state / name / "value.txt").read_text(), "candidate")
            self.assertTrue(cache_was_seeded)
            self.assertFalse((state / ".promotion-backup").exists())

    def test_restores_previous_runtime_when_active_start_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = self.create_active_state(Path(temporary))
            active_starts = 0

            def start_runtime(_projects, target, _instance, **_kwargs):
                nonlocal active_starts
                if target != state:
                    self.candidate_side_effect(target)
                    return
                active_starts += 1
                if active_starts == 1:
                    raise RuntimeError("new runtime failed")

            with patch.object(manage, "start_runtime", side_effect=start_runtime), \
                    patch.object(manage, "stop_runtime"), \
                    patch.object(manage, "available_port", return_value=43281):
                with self.assertRaisesRegex(RuntimeError, "previous runtime was restored"):
                    manage.promote_runtime([Path("project")], state, "test")

            for name in ("compiled", "connector", "engine"):
                self.assertEqual((state / name / "value.txt").read_text(), "previous")
            self.assertEqual(active_starts, 2)


class RuntimeConfigurationTest(unittest.TestCase):
    def test_configure_port_preserves_secrets(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary) / "state"
            env_file = state / "runtime.env"
            manage.ensure_environment(state, env_file)
            before = manage.environment_values(env_file)

            manage.configure_port(state, 43281)
            after = manage.environment_values(env_file)

            self.assertEqual(after["DATAPATH_GRAPHQL_PORT"], "43281")
            self.assertEqual(after["STEAMPIPE_DATABASE_PASSWORD"], before["STEAMPIPE_DATABASE_PASSWORD"])
            self.assertEqual(after["NDC_DATABASE_PASSWORD"], before["NDC_DATABASE_PASSWORD"])

    def test_rejects_invalid_ports(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary) / "state"
            for port in (0, 65536):
                with self.assertRaisesRegex(ValueError, "between 1 and 65535"):
                    manage.configure_port(state, port)


class RuntimeImageTest(unittest.TestCase):
    def test_local_services_include_sqlite_connector_for_build_and_pull(self):
        self.assertIn("sqlite-connector", manage.LOCAL_IMAGE_SERVICES)

        for action in ("build", "pull"):
            with self.subTest(action=action):
                calls = []

                def record_run(arguments, **_kwargs):
                    calls.append(arguments)

                with tempfile.TemporaryDirectory() as temporary, \
                        patch.object(manage, "run", side_effect=record_run), \
                        patch.object(manage, "build_metadata"), \
                        patch.object(manage, "smoke_test"):
                    state = Path(temporary) / "state"
                    manage.start_runtime(
                        [], state, "test", compile=False,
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
                '{"queries":{"todo_list":{"document":"query TodoList { todos }"}}}'
            )
            queries = []

            def graphql_request(_port, query):
                queries.append(query)
                if query == "query { __typename }":
                    return {"data": {"__typename": "Query"}}
                return {"data": {"todos": []}}

            with patch.object(manage, "graphql_request", side_effect=graphql_request):
                manage.smoke_test(env_file, root / "compiled")

            self.assertEqual(
                queries,
                ["query { __typename }", "query TodoList { todos }"],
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
            query = "query ProjectTaskTimeline { main__tasks__task_timeline { uuid } }"
            (resources / "main.json").write_text(json.dumps({
                "queries": {"task_timeline": {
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
                return {"data": {"main__tasks__task_timeline": []}}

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


if __name__ == "__main__":
    unittest.main()
