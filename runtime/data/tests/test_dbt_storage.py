import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from runtime.data.scripts.dbt_storage import dbt_executable, deploy_resource


class DbtStorageTest(unittest.TestCase):
    @unittest.skipUnless(dbt_executable(), "requires dbt-sqlite")
    def test_clean_restart_and_incompatible_table(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            resource = root / "example"
            project = resource / "dbt"
            models = project / "models"
            models.mkdir(parents=True)
            (project / "dbt_project.yml").write_text("name: example\nversion: '1.0'\nprofile: datapath_sqlite\n")
            (project / "packages.yml").write_text("packages:\n  - local: \"{{ env_var('DATAPATH_DBT_PACKAGES_ROOT') }}/datapath_browse\"\n")
            definition = models / "events.sql"
            definition.write_text("{{ config(materialized='datapath_table') }}\nid TEXT PRIMARY KEY NOT NULL")
            (models / "summary.sql").write_text("{{ config(materialized='view') }}\nselect id from {{ ref('events') }}")
            database = root / "storage/events.sqlite"
            deploy_resource(resource, database)
            with closing(sqlite3.connect(database)) as db, db:
                db.execute("insert into events values ('original')")
            deploy_resource(resource, database)
            with closing(sqlite3.connect(database)) as db, db:
                self.assertEqual(db.execute("select * from summary").fetchall(), [("original",)])
            definition.write_text(definition.read_text() + ", changed INTEGER")
            with self.assertRaisesRegex(RuntimeError, "events"):
                deploy_resource(resource, database)
            with closing(sqlite3.connect(database)) as db, db:
                self.assertEqual(db.execute("select * from events").fetchall(), [("original",)])
