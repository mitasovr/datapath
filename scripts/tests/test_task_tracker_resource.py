import json
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
RESOURCE_ROOT = REPOSITORY_ROOT / ".datapath/resources/main"
GANTT_PATH = RESOURCE_ROOT / "visualizations/project-gantt.vl.json"
QUERY_PATH = RESOURCE_ROOT / "graphql/task-timeline.graphql"
SQL_PATH = RESOURCE_ROOT / "storage/task-timeline.sql"
TRACKER_DOCUMENTATION_PATH = REPOSITORY_ROOT / "docs/15-project-task-tracker.md"
TRACKER_SKILL_PATH = REPOSITORY_ROOT / ".agents/skills/project-task-tracker/SKILL.md"
WEB_STYLES_PATH = REPOSITORY_ROOT / "runtime/frontend/apps/web/src/styles.css"


class TaskTrackerResourceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.gantt = json.loads(GANTT_PATH.read_text(encoding="utf-8"))
        self.query = QUERY_PATH.read_text(encoding="utf-8")
        self.sql = SQL_PATH.read_text(encoding="utf-8")

    def params_by_name(self) -> dict[str, dict]:
        params = list(self.gantt.get("params", []))
        for layer in self.gantt.get("layer", []):
            params.extend(layer.get("params", []))
        return {param["name"]: param for param in params}

    def test_timeline_uses_second_precision_and_stable_creation_order(self) -> None:
        params = self.params_by_name()
        selected_time = params["selected_time"]

        self.assertEqual(selected_time["bind"]["input"], "range")
        self.assertEqual(
            (
                selected_time["bind"]["min"],
                selected_time["bind"]["max"],
                selected_time["bind"]["step"],
            ),
            (0, 1, 0.000001),
        )
        self.assertIn("task_created_at", self.query)
        self.assertIn("task_created_at", self.sql)
        self.assertIn("creation_sort_key", self.query)
        self.assertIn("creation_sort_key", self.sql)
        self.assertNotIn("timeline_sort_key", self.query)

        spec_text = json.dumps(self.gantt, sort_keys=True)
        self.assertIn('"field": "hierarchy_sort_key"', spec_text)
        self.assertIn("/ 1000) * 1000", spec_text)
        self.assertNotIn("selected_ms + 43200000", spec_text)
        self.assertNotIn("datum.selected_ms + 43200000", spec_text)

    def test_tree_order_keeps_descendants_with_parent_and_sorts_siblings_by_creation(self) -> None:
        spec_text = json.dumps(self.gantt, sort_keys=True)
        documentation = TRACKER_DOCUMENTATION_PATH.read_text(encoding="utf-8")
        metadata = (RESOURCE_ROOT / "hasura/subgraph.json").read_text(encoding="utf-8")

        self.assertIn("hierarchy_sort_key", self.sql)
        self.assertIn("hierarchy_sort_key", self.query)
        self.assertIn('"hierarchy_sort_key"', metadata)
        self.assertIn('"field": "hierarchy_sort_key"', spec_text)
        self.assertNotIn('"field": "creation_sort_key"', spec_text)
        self.assertIn("siblings are ordered by creation time", documentation)

    def test_status_legend_is_an_all_selected_client_side_multiselect(self) -> None:
        params = self.params_by_name()
        status_filter = params["status_filter"]
        expected_statuses = {
            "not_started",
            "in_progress",
            "blocked",
            "verified",
            "rejected",
        }

        self.assertEqual(status_filter["bind"], "legend")
        self.assertEqual(status_filter["select"]["type"], "point")
        self.assertEqual(status_filter["select"]["fields"], ["status"])
        self.assertEqual(status_filter["select"]["toggle"], "true")
        self.assertEqual(
            {entry["status"] for entry in status_filter["value"]},
            expected_statuses,
        )

    def test_status_filter_applies_only_to_leaves_without_related_task_expansion(self) -> None:
        params = self.params_by_name()
        self.assertNotIn("relationship_depth", params)
        self.assertIn("related_uuid", self.query)
        self.assertIn("related_uuid", self.sql)
        self.assertIn("has_children", self.query)
        self.assertIn("has_children", self.sql)
        self.assertNotIn("distance_not_started", self.query)
        self.assertNotIn("distance_rejected", self.query)
        self.assertNotIn("graph_walk", self.sql)
        self.assertNotIn("kind", self.query)

        spec_text = json.dumps(self.gantt, sort_keys=True)
        self.assertIn("datum.current_snapshot.has_children === '1'", spec_text)
        self.assertIn("vlSelectionTest", spec_text)
        self.assertNotIn("Related tasks", spec_text)
        self.assertNotIn("current_distance_", spec_text)
        self.assertNotIn('"field": "kind"', spec_text)

    def test_left_column_uses_relationship_tree_and_full_chain_tooltip(self) -> None:
        spec_text = json.dumps(self.gantt, sort_keys=True)

        self.assertIn("relationship_depth", self.query)
        self.assertIn("relationship_path", self.query)
        self.assertIn("display_ancestry", self.sql)
        self.assertIn("relationship_depth", self.sql)
        self.assertIn("relationship_path", self.sql)
        self.assertIn('"field": "relationship_path"', spec_text)
        self.assertNotIn('"dx": -270', spec_text)
        self.assertNotIn('"labelPadding": 270', spec_text)
        self.assertNotIn('"labelColor": "transparent"', spec_text)

    def test_tree_labels_do_not_change_the_row_domain_or_wrap(self) -> None:
        y_fields = [
            layer.get("encoding", {}).get("y", {}).get("field")
            for layer in self.gantt.get("layer", [])
            if "y" in layer.get("encoding", {})
        ]
        text_layers = [
            layer
            for layer in self.gantt.get("layer", [])
            if layer.get("mark", {}).get("type") == "text"
        ]

        self.assertTrue(y_fields)
        self.assertEqual(set(y_fields), {"uuid"})
        self.assertEqual(len(text_layers), 1)
        text_mark = text_layers[0]["mark"]
        self.assertEqual(text_layers[0]["encoding"]["text"]["field"], "display_title")
        self.assertEqual(text_mark["align"], "left")
        self.assertIn("monospace", text_mark["font"])
        self.assertGreater(text_mark["limit"], 0)
        self.assertLessEqual(self.gantt["padding"]["left"], 16)
        self.assertEqual(
            self.gantt["layer"][0]["encoding"]["x"]["scale"]["rangeMin"],
            410,
        )

    def test_tracker_workflow_describes_relationships_instead_of_hierarchy(self) -> None:
        documentation = TRACKER_DOCUMENTATION_PATH.read_text(encoding="utf-8")
        skill = TRACKER_SKILL_PATH.read_text(encoding="utf-8")

        self.assertIn("related_uuid", documentation)
        self.assertIn("relationship graph", documentation.lower())
        self.assertNotIn("## Task hierarchy", documentation)
        self.assertNotIn("correct hierarchy level", documentation)
        self.assertNotIn("correct hierarchy level", skill)
        self.assertNotIn("parent, kind", skill)

    def test_vega_parameter_controls_render_above_the_chart(self) -> None:
        styles = WEB_STYLES_PATH.read_text(encoding="utf-8")

        self.assertIn(".dp-visualization.vega-embed.fit-x", styles)
        self.assertIn("flex-direction: column", styles)
        self.assertIn(".dp-visualization .vega-bindings", styles)
        self.assertIn("order: -1", styles)


if __name__ == "__main__":
    unittest.main()
