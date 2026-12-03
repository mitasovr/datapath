import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts import test_docker_acceptance as acceptance


class DockerAcceptanceProjectTest(unittest.TestCase):
    def test_staged_example_is_self_contained_and_valid(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory).resolve()
            project = acceptance.stage_project(workspace)
            manifest = project / ".datapath/project.json"
            document = json.loads(manifest.read_text())
            resources = [(manifest.parent / entry["path"]).resolve() for entry in document["resources"]]
            self.assertTrue(all(path.is_relative_to(project) for path in resources))
            self.assertTrue({"main", "incoming_files"} <= {path.name for path in resources})
            self.assertTrue((manifest.parent / document["data"]["path"]).resolve().is_relative_to(workspace))
            result = subprocess.run(
                [sys.executable, str(acceptance.CLI), "validate", "--project", str(project)],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
