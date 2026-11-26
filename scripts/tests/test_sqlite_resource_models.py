import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]
RESOURCES = {
    "main": ROOT / ".datapath/resources/main",
    "incoming_files": ROOT / ".datapath/resources/incoming_files",
    **{
        name: ROOT / "examples/ui-vega/.datapath/resources" / name
        for name in ("banking", "inventory", "todos")
    },
}


class SqliteResourceModelsTest(unittest.TestCase):
    def test_sqlite_resources_declare_storage_in_dbt(self):
        for name, resource in RESOURCES.items():
            with self.subTest(resource=name):
                manifest = json.loads((resource / "index.json").read_text())
                self.assertEqual(set(manifest["storage"]), {"driver", "path"})
                self.assertFalse((resource / "storage").exists())
                self.assertFalse((resource / "data-types").exists())
                models = resource / "dbt/models"
                self.assertIn("profile: datapath_sqlite", (models.parent / "dbt_project.yml").read_text())
                for declaration in manifest["dataTypes"]:
                    self.assertTrue((resource / declaration["schema"]).is_file())
                    self.assertIn(
                        "materialized='datapath_table'",
                        (models / f"{declaration['table']}.sql").read_text(),
                    )
                    if check := declaration.get("writeCheck"):
                        self.assertIn("materialized='view'", (models / f"{check}.sql").read_text())
