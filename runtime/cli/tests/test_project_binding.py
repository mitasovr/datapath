import json
from pathlib import Path
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))

from project_binding import ProjectBinding


class ProjectBindingTest(unittest.TestCase):
    def create_project(self, root: Path, name: str) -> Path:
        project = root / name / ".datapath"
        project.mkdir(parents=True)
        (project / "project.json").write_text(json.dumps({
            "version": 1,
            "id": name,
            "defaultResource": "main",
            "resources": [{"path": "resources/main", "prefix": "main"}],
        }))
        return project

    def test_persists_one_canonical_project_path_atomically(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state = root / "state"
            project = self.create_project(root, "first")

            binding = ProjectBinding(state)
            value = binding.bind(project, watch=True)

            self.assertEqual(value, {
                "version": 1,
                "path": str(project.resolve()),
                "watch": True,
            })
            self.assertEqual(binding.read(), value)
            self.assertFalse((state / "project-binding.json.tmp").exists())

    def test_rejects_implicit_project_replacement(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            binding = ProjectBinding(root / "state")
            first = self.create_project(root, "first")
            second = self.create_project(root, "second")
            binding.bind(first, watch=True)

            with self.assertRaisesRegex(RuntimeError, "already bound"):
                binding.bind(second, watch=True)

            self.assertEqual(binding.project(), first.resolve())

    def test_rejects_missing_or_moved_bound_project(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state = root / "state"
            project = self.create_project(root, "first")
            binding = ProjectBinding(state)
            binding.bind(project, watch=True)
            (project / "project.json").unlink()

            with self.assertRaisesRegex(RuntimeError, "does not exist"):
                binding.project()


if __name__ == "__main__":
    unittest.main()
