from pathlib import Path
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

            def start_runtime(_projects, target, _instance, **_kwargs):
                if target != state:
                    self.candidate_side_effect(target)

            with patch.object(manage, "start_runtime", side_effect=start_runtime), \
                    patch.object(manage, "stop_runtime"), \
                    patch.object(manage, "available_port", return_value=43281):
                manage.promote_runtime([Path("project")], state, "test")

            for name in ("compiled", "connector", "engine"):
                self.assertEqual((state / name / "value.txt").read_text(), "candidate")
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


if __name__ == "__main__":
    unittest.main()
