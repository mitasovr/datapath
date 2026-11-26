import json
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
RESOURCE_ROOT = REPOSITORY_ROOT / ".datapath/resources/main"
RESOURCE_INDEX_PATH = RESOURCE_ROOT / "index.json"
SPEC_PATH = RESOURCE_ROOT / "visualizations/project-gantt.task-tracker.json"
QUERY_PATH = RESOURCE_ROOT / "graphql/task-timeline.graphql"
SQL_PATH = RESOURCE_ROOT / "dbt/models/task_timeline.sql"
TRACKER_DOCUMENTATION_PATH = REPOSITORY_ROOT / "docs/15-project-task-tracker.md"
TRACKER_SKILL_PATH = REPOSITORY_ROOT / ".agents/skills/project-task-tracker/SKILL.md"


class TaskTrackerResourceTest(unittest.TestCase):
    def test_visualization_uses_the_task_tracker_renderer(self) -> None:
        resource = json.loads(RESOURCE_INDEX_PATH.read_text(encoding="utf-8"))
        entrypoint = resource["entrypoint"]["interface"]
        interface_path = RESOURCE_ROOT / next(
            interface["file"] for interface in resource["interfaces"] if interface["id"] == entrypoint
        )
        interface = json.loads(interface_path.read_text(encoding="utf-8"))
        tracker = interface["elements"]["gantt"]
        specification = json.loads(SPEC_PATH.read_text(encoding="utf-8"))

        self.assertEqual(tracker["type"], "TaskTracker")
        self.assertEqual(tracker["props"]["data"]["queryId"], "task_timeline")
        self.assertEqual(
            tracker["props"]["data"]["resultPath"],
            ["data", "main__tasks__task_timeline"],
        )
        self.assertEqual(
            (interface_path.parent / tracker["props"]["spec"]["$file"]).resolve(),
            SPEC_PATH,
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
