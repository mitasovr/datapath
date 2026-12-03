import json
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
IOS_REPOSITORY_ROOT = REPOSITORY_ROOT.parent / "datapath-ios"
COVERAGE_MANIFEST = REPOSITORY_ROOT / "docs/20-first-release-test-coverage.json"

AUDITED_TASKS = {
    "DP-2989E",
    "DP-30B1F",
    "DP-34032",
    "DP-39F7C",
    "DP-4CA91",
    "DP-7063E",
    "DP-7A3CD",
    "DP-8FCDA",
    "DP-9D09A",
    "DP-C541C",
    "DP-DB1C1",
    "DP-DB9B3",
    "DP-F9539",
    "DP-FD6B5",
}


class FirstReleaseCoverageTest(unittest.TestCase):
    def test_every_audited_behavior_has_existing_executable_evidence(self) -> None:
        self.assertTrue(
            COVERAGE_MANIFEST.is_file(),
            "Create docs/20-first-release-test-coverage.json before the audit can pass",
        )
        manifest = json.loads(COVERAGE_MANIFEST.read_text(encoding="utf-8"))
        tasks = manifest["tasks"]
        task_ids = {task["task_id"] for task in tasks}
        self.assertEqual(AUDITED_TASKS, task_ids)

        roots = {
            "datapath": REPOSITORY_ROOT,
            "datapath-ios": IOS_REPOSITORY_ROOT,
        }
        behavior_ids: set[str] = set()
        for task in tasks:
            self.assertTrue(task["title"].strip(), task["task_id"])
            self.assertTrue(task["behaviors"], task["task_id"])
            for behavior in task["behaviors"]:
                with self.subTest(task=task["task_id"], behavior=behavior.get("id")):
                    behavior_id = behavior["id"]
                    self.assertNotIn(behavior_id, behavior_ids)
                    behavior_ids.add(behavior_id)
                    self.assertTrue(behavior["requirement"].strip())
                    self.assertTrue(behavior["evidence"])
                    for evidence in behavior["evidence"]:
                        root = roots[evidence["repository"]]
                        evidence_path = root / evidence["path"]
                        with self.subTest(evidence=evidence["path"]):
                            if root == IOS_REPOSITORY_ROOT and not root.is_dir():
                                self.skipTest("datapath-ios companion checkout is absent")
                            self.assertTrue(
                                evidence_path.is_file(),
                                f"Missing evidence for {behavior_id}: {evidence_path}",
                            )


if __name__ == "__main__":
    unittest.main()
