import json
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
RESOURCE_ROOT = REPOSITORY_ROOT / ".datapath/resources/tasktracker"
RESOURCE_INDEX_PATH = RESOURCE_ROOT / "index.json"
QUERY_PATH = RESOURCE_ROOT / "graphql/task-timeline.graphql"
SQL_PATH = RESOURCE_ROOT / "dbt/models/task_timeline.sql"
TRACKER_DOCUMENTATION_PATH = REPOSITORY_ROOT / "docs/15-project-task-tracker.md"
TRACKER_SKILL_PATH = REPOSITORY_ROOT / ".agents/skills/project-task-tracker/SKILL.md"


class TaskTrackerResourceTest(unittest.TestCase):
    def test_catalog_and_tracker_are_separate(self):
        for project in [REPOSITORY_ROOT / ".datapath", REPOSITORY_ROOT / "examples/ui-vega/.datapath"]:
            manifest = json.loads((project / "project.json").read_text())
            self.assertEqual(manifest["defaultResource"], "main")
            resources = {r["prefix"]: (project / r["path"]).resolve() for r in manifest["resources"]}
            self.assertNotIn("todos", resources)
            self.assertEqual(resources["tasktracker"], RESOURCE_ROOT)
            self.assertEqual(json.loads((resources["main"] / "index.json").read_text())["id"], "main")
            catalog = json.loads((resources["main"] / "ui/main.json").read_text())
            self.assertEqual(catalog["elements"][catalog["root"]]["type"], "ResourceWorker")

    def test_tracker_mounts_only_its_resource_worker(self) -> None:
        resource = json.loads(RESOURCE_INDEX_PATH.read_text(encoding="utf-8"))
        entrypoint = resource["entrypoint"]["interface"]
        interface_path = RESOURCE_ROOT / next(
            interface["file"] for interface in resource["interfaces"] if interface["id"] == entrypoint
        )
        interface = json.loads(interface_path.read_text(encoding="utf-8"))
        self.assertEqual(list(interface["elements"]), [interface["root"]])
        worker = interface["elements"][interface["root"]]
        self.assertEqual(worker["type"], "ResourceWorker")
        for key in ("script", "styles"):
            asset = interface_path.parent / worker["props"][key]["$file"]
            self.assertTrue(0 < asset.stat().st_size <= 800000)
        self.assertIn("tasktracker__tasks__task_timeline", asset.with_suffix(".js").read_text())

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
