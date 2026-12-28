import importlib.util
import json
from pathlib import Path
import shutil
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
            source_manifest = build_release_archive.REPOSITORY / "examples/basic/.datapath/project.json"
            original = source_manifest.read_bytes()
            build_release_archive.build_archive("test", archive)
            self.assertEqual(source_manifest.read_bytes(), original)
            with tarfile.open(archive) as source:
                names = set(source.getnames())
                source.extractall(temporary, filter="data")

            self.assertIn("datapath-test/runtime/cli/datapath.py", names)
            self.assertIn("datapath-test/runtime/data/compose.yaml", names)
            self.assertIn("datapath-test/examples/basic/.datapath/project.json", names)
            self.assertIn("datapath-test/skills/datapath-runtime/SKILL.md", names)
            self.assertFalse(any("/.git/" in name for name in names))
            self.assertFalse(any("node_modules" in name for name in names))
            installation = Path(temporary) / "datapath-test"
            cli = installation / "runtime/cli/datapath.py"
            starter = Path(temporary) / "new-project"
            subprocess.run([sys.executable, cli, "init", starter], cwd=temporary,
                           check=True, capture_output=True)
            subprocess.run([sys.executable, cli, "validate", "--project", starter / ".datapath"],
                           cwd=temporary, check=True, capture_output=True)
            self.assertTrue((starter / ".datapath/resources/main/ui/bundle.js").is_file())
            example = (installation / "examples/basic").resolve()
            project = example / ".datapath"
            manifest = json.loads((project / "project.json").read_text())
            for resource in manifest["resources"]:
                self.assertTrue((project / resource["path"]).resolve().is_relative_to(example))
            self.assertTrue(
                (project / manifest["data"]["path"]).resolve().is_relative_to(installation.resolve())
            )
            self.assertTrue((project / "resources/main/ui/bundle.js").is_file())
            for name in ("tasktracker",):
                resource = project / "resources" / name
                self.assertTrue((resource / "index.json").is_file())
                self.assertTrue((resource / "dbt/dbt_project.yml").is_file())

            relocated = Path(temporary) / "standalone-example"
            shutil.copytree(example, relocated)
            shutil.rmtree(example)
            subprocess.run(
                [sys.executable, str(installation / "runtime/cli/datapath.py"),
                 "validate", "--project", str(relocated / ".datapath")],
                cwd=temporary,
                check=True,
                capture_output=True,
                text=True,
            )

    def test_basic_project_owns_all_resources_and_keeps_data_bindings(self):
        repository = build_release_archive.REPOSITORY
        project = repository / "examples/basic/.datapath"
        manifest = json.loads((project / "project.json").read_text())
        resources = {entry["prefix"]: Path(entry["path"]) for entry in manifest["resources"]}
        self.assertFalse((repository / ".datapath/project.json").exists())
        self.assertFalse(any(".datapath-data/" in str(p) for p in build_release_archive.distribution_files()))
        self.assertTrue(all(path.parent == Path("resources") for path in resources.values()))
        for prefix, resource in (("main", "main"), ("tasktracker", "tasktracker")):
            path = resources[prefix]
            self.assertFalse(path.is_absolute())
            self.assertEqual((project / path).resolve(), project / "resources" / resource)

        bindings = {r["prefix"]: (project / r["data"]["path"]).resolve()
                    for r in manifest["resources"] if "data" in r}
        self.assertEqual(bindings["main"], repository / ".datapath-data/catalog")
        self.assertEqual(bindings["tasktracker"], repository / ".datapath-data/main")

    def test_external_resource_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            repository = root / "repository"
            project = repository / "examples/test/.datapath"
            project.mkdir(parents=True)
            for external in (root / "external", repository / ".datapath/resources/external"):
                with self.subTest(path=external):
                    external.mkdir(parents=True)
                    (external / "index.json").write_text("{}")
                    manifest = project / "project.json"
                    manifest.write_text(json.dumps({"resources": [{"path": str(external)}]}))
                    with (
                        patch.object(build_release_archive, "REPOSITORY", repository),
                        patch.object(build_release_archive, "distribution_files", return_value=[manifest]),
                        patch.object(build_release_archive, "git_files", return_value=[external / "index.json"]),
                        self.assertRaisesRegex(ValueError, "outside the example"),
                    ):
                        build_release_archive.build_archive("test", root / "test.tar.gz")


if __name__ == "__main__":
    unittest.main()
