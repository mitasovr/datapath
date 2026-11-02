import json
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
RESOURCE_ROOT = REPOSITORY_ROOT / ".datapath/resources/main"
VISUALIZATION_PATH = RESOURCE_ROOT / "visualizations/project-gantt.json"
SPEC_PATH = RESOURCE_ROOT / "visualizations/project-gantt.task-tracker.json"
QUERY_PATH = RESOURCE_ROOT / "graphql/task-timeline.graphql"
SQL_PATH = RESOURCE_ROOT / "storage/task-timeline.sql"
TRACKER_DOCUMENTATION_PATH = REPOSITORY_ROOT / "docs/15-project-task-tracker.md"
TRACKER_SKILL_PATH = REPOSITORY_ROOT / ".agents/skills/project-task-tracker/SKILL.md"


class TaskTrackerResourceTest(unittest.TestCase):
    def test_visualization_uses_the_task_tracker_renderer(self) -> None:
        visualization = json.loads(VISUALIZATION_PATH.read_text(encoding="utf-8"))
        specification = json.loads(SPEC_PATH.read_text(encoding="utf-8"))

        self.assertEqual(visualization["renderer"], "task-tracker")
        self.assertEqual(
            visualization["data"]["resultPath"],
            ["data", "main__tasks__task_timeline"],
        )
        self.assertEqual(
            visualization["spec"],
            {"$file": "project-gantt.task-tracker.json"},
        )
        self.assertGreater(specification["rowHeight"], 0)
        self.assertGreater(specification["initialTaskWidth"], 0)
        self.assertGreater(specification["timelineDayWidth"], 0)

    def test_timeline_contract_exposes_the_ordered_event_stream(self) -> None:
        query = QUERY_PATH.read_text(encoding="utf-8")
        sql = SQL_PATH.read_text(encoding="utf-8")

        for field in ("event_uuid", "task_id", "event_order", "field", "value"):
            self.assertIn(field, sql)
        for field in ("event_uuid", "uuid", "task_id", "field", "value"):
            self.assertIn(field, query)
        self.assertIn("order_by: [{created_at: asc}, {event_order: asc}]", query)

    def test_documentation_and_skill_require_form_api_event_writes(self) -> None:
        documentation = TRACKER_DOCUMENTATION_PATH.read_text(encoding="utf-8")
        skill = TRACKER_SKILL_PATH.read_text(encoding="utf-8")

        self.assertIn("relationship graph", documentation)
        self.assertIn("Form API", documentation)
        self.assertIn("status = in_progress", documentation)
        self.assertIn("Test plan", documentation)
        self.assertIn("All journal mutations must use the supported Form API", skill)


if __name__ == "__main__":
    unittest.main()
