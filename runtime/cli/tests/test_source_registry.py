import json
from pathlib import Path
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))

from source_registry import SourceRegistry, project_directory


class SourceRegistryTest(unittest.TestCase):
    def create_project(self, root: Path, project_id: str) -> Path:
        project = root / project_id / ".datapath"
        project.mkdir(parents=True)
        (project / "project.json").write_text(json.dumps({
            "version": 1,
            "id": project_id,
            "resources": [{"path": "resources/main"}],
        }))
        return project

    def test_add_update_list_and_remove_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state = root / "state"
            project = self.create_project(root, "analytics")
            registry = SourceRegistry(state)

            source = registry.add(project.parent, watch=True)
            self.assertEqual(source["id"], "analytics")
            self.assertTrue(source["watch"])
            self.assertEqual(project_directory(project.parent), project.resolve())

            registry.add(project, watch=False)
            self.assertFalse(registry.sources()[0]["watch"])
            registry.remove("analytics")
            self.assertEqual(registry.sources(), [])

    def test_rejects_duplicate_project_id_from_another_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            registry = SourceRegistry(root / "state")
            first = self.create_project(root / "first", "analytics")
            second = self.create_project(root / "second", "analytics")
            registry.add(first, watch=False)

            with self.assertRaisesRegex(RuntimeError, "already registered"):
                registry.add(second, watch=False)


if __name__ == "__main__":
    unittest.main()
