import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from runtime.data.scripts.dbt_storage import dbt_executable, deploy_resource


class DbtStorageTest(unittest.TestCase):
    @unittest.skipUnless(dbt_executable(), "requires dbt-sqlite")
    def test_selected_build_reads_an_attached_database_and_event_vars(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            resource = root / "consumer"
            models = resource / "dbt/models"
            models.mkdir(parents=True)
            (models.parent / "dbt_project.yml").write_text(
                "name: consumer\nversion: '1.0'\nprofile: datapath_sqlite\n"
            )
            (models / "accepted.sql").write_text(
                "{{ config(materialized='table', tags=['upload']) }}\n"
                "select id from uploader.files where id = {{ var('unique_key') }}"
            )
            (models / "unrelated.sql").write_text("select * from missing_table")
            source = root / "source.sqlite"
            with closing(sqlite3.connect(source)) as db, db:
                db.executescript("create table files(id); insert into files values (42), (43);")
            database = root / "consumer.sqlite"
            deploy_resource(resource, database, attachments={"uploader": source},
                            selector="tag:upload+", variables={"unique_key": 42})
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual(db.execute("select id from accepted").fetchall(), [(42,)])
            (models / "accepted.sql").write_text(
                "{{ config(materialized='table', tags=['upload'], "
                "pre_hook='delete from uploader.files') }}\nselect 1 as id"
            )
            with self.assertRaisesRegex(RuntimeError, "readonly"):
                deploy_resource(resource, database, attachments={"uploader": source},
                                selector="tag:upload+")
            with closing(sqlite3.connect(source)) as db:
                self.assertEqual(db.execute("select count(*) from files").fetchone(), (2,))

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
