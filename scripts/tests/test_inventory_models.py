import json
from pathlib import Path
import sqlite3
import unittest

from scripts.sqlite_test_support import model_sql


EXAMPLE = Path(__file__).resolve().parents[2] / "examples/ui-vega/.datapath"
INVENTORY = EXAMPLE / "resources/inventory"


class InventoryModelsTest(unittest.TestCase):
    def test_inventory_reads_generic_and_existing_imports_without_publication(self):
        with sqlite3.connect(":memory:") as connection:
            connection.execute("CREATE TABLE inventory_imports(uuid TEXT, created_at TEXT, items TEXT)")
            def upload(rows):
                return {
                    "meta": {"fileName": "inventory.csv", "mediaType": "text/csv"},
                    "tables": [{"name": "", "columns": ["SKU", "Item", "On hand"], "rows": rows}],
                }

            sample = [
                [{"sku": "A", "label": "Lamp", "quantity": "7"}],
                upload([["A", "Lamp", "7"], ["B", "Notebook", "0"]]),
                [upload([["C", "Marker", "2"]]), upload([["D", "Desk", "3"]])],
                {
                    "meta": {"fileName": "inventory.xlsx", "mediaType": "application/octet-stream"},
                    "tables": [{
                        "name": "Stock", "kind": "worksheet", "visibility": "visible",
                        "origin": [0, 0], "formulas": [],
                        "rows": [["SKU", "Item", "On hand"], ["E", "Chair", 4]],
                    }],
                },
            ]
            for index, items in enumerate(sample):
                connection.execute(
                    "INSERT INTO inventory_imports VALUES (?, '', ?)", (index, json.dumps(items))
                )
            for model in ("inventory_stage", "inventory_items"):
                connection.execute(f"CREATE VIEW {model} AS " + model_sql(INVENTORY, model))
            self.assertEqual(
                connection.execute("SELECT * FROM inventory_items ORDER BY sku").fetchall(),
                [("A", "Lamp", 7), ("B", "Notebook", 0), ("C", "Marker", 2), ("D", "Desk", 3), ("E", "Chair", 4)],
            )

    def test_file_field_declares_its_sqlite_storage_types(self):
        schema = json.loads((INVENTORY / "schemas/import.json").read_text())
        self.assertEqual(set(schema["properties"]["items"]["type"]), {"array", "object"})

    def test_example_does_not_activate_legacy_banking(self):
        project = json.loads((EXAMPLE / "project.json").read_text())
        self.assertNotIn("resources/banking", [resource["path"] for resource in project["resources"]])
