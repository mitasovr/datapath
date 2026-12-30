import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch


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
                source.extractall(temporary, filter="data")

            self.assertIn("datapath-test/runtime/cli/datapath.py", names)
            self.assertIn("datapath-test/runtime/data/compose.yaml", names)
            self.assertFalse(any("/.datapath-data/" in name for name in names))
            self.assertIn("datapath-test/skills/datapath-runtime/SKILL.md", names)
            self.assertFalse(any("/.git/" in name for name in names))
            self.assertFalse(any("node_modules" in name for name in names))
            installation = Path(temporary) / "datapath-test"
            cli = installation / "runtime/cli/datapath.py"
            starter = Path(temporary) / "new-project"
            subprocess.run([sys.executable, cli, "init", starter], cwd=temporary,
                           check=True, capture_output=True)
            store = Path(temporary) / "store"
            store.mkdir()
            subprocess.run([sys.executable, cli, "validate", "--resource", starter, "--resource-store", store],
                           cwd=temporary, check=True, capture_output=True)
            self.assertTrue((starter / "ui/bundle.js").is_file())
            basic = installation / "examples/basic"
            relocated = basic.rename(Path(temporary) / "standalone-example")
            self.assertFalse((relocated / ".datapath").exists())
            self.assertTrue((relocated / "main/ui/bundle.js").is_file())
            self.assertTrue((relocated / "tasktracker/dbt/dbt_project.yml").is_file())
            packages = sorted(relocated.glob("*/index.json"))
            self.assertEqual([p.parent.name for p in packages], sorted(
                p.parent.name for p in (build_release_archive.REPOSITORY / "examples/basic").glob("*/index.json")
            ))
            for manifest in packages:
                index = json.loads(manifest.read_text())
                directory = store / index["id"]
                directory.mkdir()
                (directory / index["version"]).symlink_to(manifest.parent, target_is_directory=True)
            for manifest in packages:
                with self.subTest(resource=manifest.parent.name):
                    result = subprocess.run(
                        [sys.executable, cli, "validate", "--resource", manifest.parent,
                         "--resource-store", store], cwd=temporary, capture_output=True, text=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_release_preserves_project_json_as_an_ordinary_package_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            resource = root / "examples/sample"
            files = {
                "index.json": json.dumps({
                    "manifestVersion": 1, "id": "sample", "version": "0.1.0",
                    "ui": {"script": "app.js"}, "schemas": [{"id": "event", "file": "project.json"}],
                }).encode(),
                "app.js": b"void 0;",
                "project.json": b'{"type": "object", "title": "Project"}\n',
                "schemas/project.json": b'{"type": "object"}',
                ".datapath/project.json": b"opaque bytes",
            }
            for name, content in files.items():
                path = resource / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            archive = root / "test.tar.gz"
            with patch.object(build_release_archive, "REPOSITORY", root), patch.object(
                    build_release_archive, "git_files", return_value=[resource / name for name in files]):
                build_release_archive.build_archive("test", archive)
            with tarfile.open(archive) as source:
                source.extractall(root, filter="data")
            restored = root / "datapath-test/examples/sample"
            for name, content in files.items():
                with self.subTest(name=name):
                    self.assertTrue((restored / name).is_file())
                    self.assertEqual((restored / name).read_bytes(), content)
            store = root / "store"
            store.mkdir()
            cli = build_release_archive.REPOSITORY / "runtime/cli/datapath.py"
            result = subprocess.run(
                [sys.executable, cli, "validate", "--resource", restored, "--resource-store", store],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
