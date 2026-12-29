"""Validate the installed authoring template without a Datapath checkout."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))
from datapath import install_agent_skill
from resource_package import pack, unpack
from validation import validate_project
sys.path.insert(0, str(CLI.parent / "data/scripts"))
from compile_resources import compile_project


class StandaloneSkillTest(unittest.TestCase):
    def test_installed_backend_example_can_be_renamed_and_packaged(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            skill, _ = install_agent_skill("codex", "project", "copy", root)
            source = root / "author" / "resource"
            shutil.copytree(skill / "assets/pricing", source)
            for path in source.rglob("*"):
                if path.is_file():
                    path.write_text(path.read_text().replace("react_demo", "quote_tool"))
            # Stand-ins isolate the package and compiler checks from Node tooling.
            (source / "ui/bundle.js").write_text("run()")
            (source / "ui/bundle.css").write_text("main{}")
            key, body = pack(source)
            self.assertEqual(key, "quote_tool")
            project = root / "target"
            release = project / "resources" / key
            unpack(body, release, key, trusted=True)
            self.assertEqual((release / "ui/plan.jsx").read_bytes(), (source / "ui/plan.jsx").read_bytes())
            (project / "project.json").write_text(json.dumps({
                "id": "test", "version": 1, "defaultResource": key,
                "resources": [{"path": "resources/" + key, "prefix": key}],
            }))
            report = validate_project(project)
            self.assertFalse(report.errors, report.diagnostics)
            compile_project(project, root / "compiled")
            registry = json.loads((root / "compiled/form-api/data-types.json").read_text())
            self.assertIn("quote_tool_selection", registry)
