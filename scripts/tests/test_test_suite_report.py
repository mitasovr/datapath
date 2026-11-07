import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_test_suite import assess, delta


class TestSuiteReportTest(unittest.TestCase):
    def test_missing_and_failed_suites_cannot_pass(self):
        self.assertEqual(assess({"rust": {"status": "pass"}}, ["rust", "browser"])["status"], "incomplete")
        result = assess({"rust": {"status": "fail"}}, ["rust", "browser"])
        self.assertEqual(result, {"status": "fail", "passed": 0, "required": 2, "score": 0.0})

    def test_scores_use_required_suites_as_denominator(self):
        result = assess({"rust": {"status": "pass"}, "browser": {"status": "not_run"}}, ["rust", "browser"])
        self.assertEqual(result, {"status": "incomplete", "passed": 1, "required": 2, "score": 50.0})

    def test_delta_preserves_zero_and_reports_denominator_changes(self):
        self.assertEqual(delta((1, 4), (0, 2)), {"points": 25.0, "total_change": 2})
        self.assertIsNone(delta((0, 0), (1, 2)))
        self.assertIsNone(delta((1, 2), None))
