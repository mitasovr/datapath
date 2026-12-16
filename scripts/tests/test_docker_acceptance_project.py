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
    def test_inventory_acceptance_expects_form_api_payload_limit(self):
        project = acceptance.REPOSITORY / "examples/ui-vega"
        invalid_batch = HTTPError("http://localhost", 400, "Bad request", {}, BytesIO())
        oversized_file = HTTPError(
            "http://localhost", 413, "Payload too large", {},
            BytesIO(b'{"code":"body_too_large"}'),
        )
        with patch.object(acceptance, "require_inventory") as require_inventory, patch.object(
            acceptance, "upload_csv", side_effect=[{}, {}, invalid_batch, oversized_file],
        ):
            acceptance.inventory_smoke_test(3281, project)
        require_inventory.assert_called_with(3281, acceptance.INVENTORY_EXPECTED)

    def test_staged_example_is_self_contained_and_valid(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory).resolve()
            project = acceptance.stage_project(workspace)
            manifest = project / ".datapath/project.json"
            document = json.loads(manifest.read_text())
            resources = [(manifest.parent / entry["path"]).resolve() for entry in document["resources"]]
            self.assertTrue(all(path.is_relative_to(project) for path in resources))
            self.assertTrue({"main", "tasktracker", "incoming_files"} <= {path.name for path in resources})
            self.assertTrue((manifest.parent / document["data"]["path"]).resolve().is_relative_to(workspace))
            result = subprocess.run(
                [sys.executable, str(acceptance.CLI), "validate", "--project", str(project)],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
