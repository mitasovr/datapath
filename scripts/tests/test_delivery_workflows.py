"""Check delivery invariants that a local suite cannot exercise on GitHub."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]


class DeliveryWorkflowTest(unittest.TestCase):
    def test_release_requires_the_same_checks_as_pull_requests(self):
        ci = yaml.safe_load((ROOT / ".github/workflows/ci.yaml").read_text())
        release = yaml.safe_load((ROOT / ".github/workflows/release.yaml").read_text())
        # PyYAML uses YAML 1.1 and interprets the unquoted "on" key as True.
        self.assertIn("workflow_call", ci.get("on", ci.get(True)))
        checks = ci["jobs"]["rust-tests"]["steps"]
        self.assertTrue(any("test --workspace --locked" in s.get("run", "") for s in checks))
        self.assertEqual(release["jobs"]["verify"]["uses"], "./.github/workflows/ci.yaml")
        self.assertIn("verify", release["jobs"]["images"]["needs"])
        self.assertIn("images", release["jobs"]["release"]["needs"])

    def test_duckdb_image_contains_the_embedded_library(self):
        image = (ROOT / "runtime/duckdb-rest/Dockerfile").read_text().split("FROM python:")[-1]
        self.assertIn("COPY --from=build /sdk/libduckdb.so", image)
        self.assertNotIn("/usr/local/bin/duckdb", image)

    def test_duckdb_integration_runs_locally_and_in_ci(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        from run_test_suite import FAST, RELEASE
        commands = FAST["duckdb"]
        self.assertEqual(commands, RELEASE["duckdb"])
        self.assertEqual(commands[0][1:], ["scripts/test_duckdb.py"])
        ci = yaml.safe_load((ROOT / ".github/workflows/ci.yaml").read_text())
        steps = ci["jobs"]["duckdb-tests"]["steps"]
        self.assertTrue(any("scripts/test_duckdb.py" in step.get("run", "") for step in steps))

    def test_compose_validation_uses_isolated_state(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        from run_test_suite import RELEASE, execute

        ci = yaml.safe_load((ROOT / ".github/workflows/ci.yaml").read_text())
        steps = ci["jobs"]["contracts"]["steps"]
        check = next(s for s in steps if "docker compose" in s.get("run", ""))
        self.assertIn("runner.temp", check.get("env", {}).get("DATAPATH_STATE_DIR", ""))
        with tempfile.TemporaryDirectory() as temporary, patch("run_test_suite.subprocess.run") as run:
            run.return_value.returncode = 0
            execute("compose-config", RELEASE["compose-config"], Path(temporary), state=temporary)
            self.assertEqual(run.call_args.kwargs["env"]["DATAPATH_STATE_DIR"], temporary)

    def test_release_publishes_every_first_party_compose_image(self):
        compose = yaml.safe_load((ROOT / "runtime/data/compose.yaml").read_text())
        release = yaml.safe_load((ROOT / ".github/workflows/release.yaml").read_text())
        expected = {
            service["image"].split("/")[-1].split(":")[0]: service["build"]["dockerfile"]
            for service in compose["services"].values() if "build" in service
        }
        actual = {
            item["image"]: item["dockerfile"]
            for item in release["jobs"]["images"]["strategy"]["matrix"]["include"]
        }
        self.assertEqual(actual, expected)
