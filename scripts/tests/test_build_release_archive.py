import importlib.util
from pathlib import Path
import tarfile
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "build_release_archive.py"
SPEC = importlib.util.spec_from_file_location("build_release_archive", SCRIPT)
build_release_archive = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_release_archive)


class BuildReleaseArchiveTest(unittest.TestCase):
    def test_archive_contains_installable_runtime_without_repository_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "datapath-test.tar.gz"
            build_release_archive.build_archive("test", archive)
            with tarfile.open(archive) as source:
                names = set(source.getnames())

            self.assertIn("datapath-test/runtime/cli/datapath.py", names)
            self.assertIn("datapath-test/runtime/data/compose.yaml", names)
            self.assertIn("datapath-test/examples/ui-vega/.datapath/project.json", names)
            self.assertIn("datapath-test/skills/datapath-runtime/SKILL.md", names)
            self.assertFalse(any("/.git/" in name for name in names))
            self.assertFalse(any("node_modules" in name for name in names))


if __name__ == "__main__":
    unittest.main()
