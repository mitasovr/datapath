"""Offline deployment of the slot example with the DuckDB journal macros."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_journal import ROOT
from test_project import deploy_image

EXAMPLE = ROOT / "examples/shop"


class SlotStorageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.db = self.root / "project.duckdb"

    def deploy(self, name):
        pins = json.loads((EXAMPLE / "app/index.json").read_text())["dependencies"]
        resource = EXAMPLE / name / pins[name]
        manifest = json.loads((resource / "index.json").read_text())
        work = self.root / name
        shutil.copytree(resource / "dbt", work / "dbt", dirs_exist_ok=True)
        if self.db.exists():
            shutil.copyfile(self.db, work / "before.duckdb")
        spec = {"ownerSchema": "dp_" + name, "journals": {
            item["type"]: {"table": item["table"]} for item in manifest["dataTypes"]
        }}
        (work / "mounts.json").write_text(json.dumps(spec))
        deploy_image(work, self.db)

    def sql(self, statement):
        output = subprocess.check_output([os.environ["DUCKDB"], "-no-agent", "-json",
                                         "-init", os.devnull, self.db, "-c", statement])
        return json.loads(output) if output else []

    def test_basket_additions_survive_redeployment(self):
        self.deploy("basket")
        items = "select product_id, product_name, quantity from dp_basket.items order by product_id"
        self.assertEqual(self.sql(items), [])
        self.sql("""insert into dp_basket.changes(uuid,created_at,operation,product_id,product_name,quantity)
                    values ('z','same','add','a','Original',2), ('y','same','add','b','Cup',1),
                           ('x','same','add','a','Cup',3)""")
        expected = [{"product_id": "a", "product_name": "Cup", "quantity": 5},
                    {"product_id": "b", "product_name": "Cup", "quantity": 1}]
        self.assertEqual(self.sql(items), expected)
        self.deploy("basket")
        self.assertEqual(self.sql(items), expected)
        self.assertEqual(self.sql("select count(*) as n from dp_basket.changes"), [{"n": 3}])

    def test_one_journal_orders_changes_and_never_carries_negative_units(self):
        self.deploy("basket")
        self.assertEqual(self.sql("select table_name from duckdb_tables() where schema_name='dp_basket'"),
                         [{"table_name": "changes"}])
        items = "select product_id, product_name, quantity from dp_basket.items order by product_id"

        def change(events):
            self.sql("insert into dp_basket.changes(uuid,created_at,product_id,operation,product_name,quantity) values "
                     + events)

        change("""('z','same','a','add','Old',3), ('y','same','a','decrease',null,null),
                  ('x','same','b','add','Other',2)""")
        other = {"product_id": "b", "product_name": "Other", "quantity": 2}
        self.assertEqual(self.sql(items), [{"product_id": "a", "product_name": "Old", "quantity": 2}, other])
        change("('w','same','a','add','New',4)")
        self.assertEqual(self.sql(items), [{"product_id": "a", "product_name": "New", "quantity": 6}, other])
        change("('v','same','a','remove',null,null)")
        self.assertEqual(self.sql(items), [other])
        change("""('u','same','a','decrease',null,null), ('t','same','a','add','Again',1),
                  ('s','same','b','remove',null,null)""")
        self.assertEqual(self.sql(items), [{"product_id": "a", "product_name": "Again", "quantity": 1}])
        change("('r','same','a','decrease',null,null), ('q','same','a','decrease',null,null)")
        self.assertEqual(self.sql(items), [])
        self.deploy("basket")
        change("('p','same','a','add','Restored',2)")
        self.assertEqual(self.sql(items), [{"product_id": "a", "product_name": "Restored", "quantity": 2}])
        self.assertEqual(self.sql("select count(*) as n from dp_basket.changes"), [{"n": 11}])
