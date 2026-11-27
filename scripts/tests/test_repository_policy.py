import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


class RepositoryPolicyTest(unittest.TestCase):
    def test_tdd_workflow_is_mandatory_in_every_agent_entry_point(self) -> None:
        policies = {
            "AGENTS.md": REPOSITORY_ROOT / "AGENTS.md",
            "task tracker documentation": REPOSITORY_ROOT / "docs/15-project-task-tracker.md",
            "task tracker skill": REPOSITORY_ROOT / ".agents/skills/project-task-tracker/SKILL.md",
        }

        for label, path in policies.items():
            with self.subTest(policy=label):
                contents = path.read_text(encoding="utf-8")
                self.assertIn("Test plan", contents)
                normalized = contents.lower()
                self.assertIn("before `status = in_progress`", normalized)
                self.assertIn("write the tests before production code", normalized)
                self.assertIn("expected failing result", normalized)
                self.assertIn("make the tests pass", normalized)
                self.assertIn("regression", normalized)

    def test_runtime_operations_require_authoritative_cli_status(self) -> None:
        contents = (REPOSITORY_ROOT / "AGENTS.md").read_text(encoding="utf-8")

        self.assertIn("`datapath status`", contents)
        self.assertIn("`unknown`", contents)
        self.assertIn("`degraded`", contents)
        policy = " ".join(contents.lower().split())
        self.assertRegex(policy, r"use `datapath status`.*?before starting, stopping, restarting, or repairing")
        self.assertRegex(policy, r"reuse a healthy, running instance.*?by default")


if __name__ == "__main__":
    unittest.main()
