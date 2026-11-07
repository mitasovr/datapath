"""Check delivery invariants that a local suite cannot exercise on GitHub."""

from pathlib import Path
import unittest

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
