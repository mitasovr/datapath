from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from scripts import test_docker_acceptance as acceptance


class DockerAcceptanceProjectTest(unittest.TestCase):
    def test_upload_acceptance_expects_duplicate_and_payload_limit_errors(self):
        duplicate = HTTPError("http://localhost", 422, "Duplicate", {}, BytesIO())
        oversized = HTTPError("http://localhost", 413, "Payload too large", {},
                              BytesIO(b'{"code":"body_too_large"}'))
        with patch.object(acceptance, "require_upload_count") as check, patch.object(
            acceptance, "upload_csv", side_effect=[{}, duplicate, oversized],
        ):
            acceptance.upload_smoke_test(3281)
        self.assertEqual([call.args for call in check.call_args_list],
                         [(3281, 0), (3281, 1), (3281, 1), (3281, 1)])

    def test_acceptance_launches_have_all_explicit_inputs(self):
        for name in ("test_docker_acceptance.py", "test_release_archive.py"):
            script = (acceptance.REPOSITORY / "scripts" / name).read_text()
            self.assertNotIn('["start", "--project"', script)
            self.assertNotIn('["restart", "--instance"', script)
            for flag in ("--resource", "--work-dir", "--resource-store", "--port"):
                self.assertIn('"' + flag + '"', script)

    def test_staged_example_is_self_contained_and_valid(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory).resolve()
            project = acceptance.stage_project(workspace)
            manifest = project / ".datapath/project.json"
            document = json.loads(manifest.read_text())
            resources = [(manifest.parent / entry["path"]).resolve() for entry in document["resources"]]
            self.assertNotIn("inventory", {path.name for path in resources})
            self.assertTrue(all(path.is_relative_to(project) for path in resources))
            self.assertTrue({"main", "tasktracker"} <= {path.name for path in resources})
            self.assertTrue((manifest.parent / document["data"]["path"]).resolve().is_relative_to(workspace))
            result = subprocess.run(
                [sys.executable, str(acceptance.CLI), "validate", "--project", str(project)],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
