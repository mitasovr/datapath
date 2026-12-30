"""Run the offline deployment entry point with real dbt and two legacy journals."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_journal import HACKER_NEWS, TARGET, deploy, deploy_resource, registry, run_sql
import manage


def deploy_image(work, db):
    env = dict(os.environ, REST_MOUNTS=str(work / "mounts.json"))
    result = subprocess.run([Path(os.environ["DATAPATH_DUCKDB_DBT"]).with_name("python"),
        "-c", "from dbt_storage import deploy_managed; from pathlib import Path; import sys; "
        "deploy_managed(*map(Path,sys.argv[1:]))", work, db, TARGET / "rest.duckdb_extension"],
        cwd=Path(manage.__file__).parent, capture_output=True, text=True, env=env)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)


def local_dbt(args, environment):
    work = Path(next(a.split(":")[0] for a in args if a.endswith(":/resource:ro")))
    db = Path(next(a[:-4] for a in args if a.endswith(":/db"))) / "project.duckdb"
    deploy_image(work, db)


class Combined(unittest.TestCase):
    def test_seed_only_provider_and_model_only_consumer(self):
        from compile_resources import compile_application

        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            app = root / "app"
            store = root / "store"
            provider = store / "catalog/1.0.0"
            (provider / "dbt/seeds").mkdir(parents=True)
            (app / "dbt/models").mkdir(parents=True)
            package = {"manifestVersion": 1, "version": "1.0.0"}
            (provider / "index.json").write_text(json.dumps(dict(package, id="catalog")))
            (app / "index.json").write_text(json.dumps(dict(package, id="shop", dependencies={"catalog": "1.0.0"})))
            items = provider / "dbt/seeds/items.csv"
            model = app / "dbt/models/items.sql"
            model.write_text("select label from dp_catalog.items")
            state = manage.bind_instance(app, root / "work", "test", "shop", store)
            compiled = state / "compiled"
            with patch.object(manage, "run", side_effect=local_dbt):
                for label in ("Cup", "Mug"):
                    items.write_text(f"id,label\n1,{label}\n")
                    compile_application(app, compiled, "shop", "test", store)
                    roots = manage.application_storage(app, state, compiled, "shop", register=True)
                    db = manage.project_database(roots)
                    self.assertFalse(json.loads((compiled / "form-api/data-types.json").read_text()))
                    self.assertFalse(json.loads((compiled / "frontend/index.json").read_text())["graphqlResources"])
                    manage.deploy_duckdb(app, state, {}, {})
                    rows = subprocess.check_output([os.environ["DUCKDB"], "-no-agent", "-json", "-init",
                                                    os.devnull, db, "-c", "select * from dp_shop.items"])
                    self.assertEqual(json.loads(rows), [{"label": label}])
                previous = db.read_bytes()
                items.write_text("id,label\n1,Unpublished\n")
                model.write_text("select missing from dp_catalog.items")
                compile_application(app, compiled, "shop", "test", store)
                with self.assertRaisesRegex(RuntimeError, "missing"):
                    manage.deploy_duckdb(app, state, {}, {})
                self.assertEqual(db.read_bytes(), previous)

    def test_managed_rest_and_absent_binding(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            db = root / "project.duckdb"
            shutil.copytree(HACKER_NEWS / "dbt",root / "dbt")
            original = registry(root)
            legacy = root / "legacy.duckdb"
            deploy(root, legacy, original)
            run_sql(legacy, original, "insert into read_events(uuid,created_at,id,is_read) values ('a','t','7',1)")
            spec = json.loads(original.read_text())
            spec.update(ownerSchema="dp_feed", journals={"mark":{"table":"read_events"}})
            mounts = root / "mounts.json"
            mounts.write_text(json.dumps(spec))
            (root / "validation").mkdir()
            (root / "validation/dp_feed.json").write_text(json.dumps(spec))
            deploy_image(root,db)
            legacy.rename(root / "retained.duckdb")
            shutil.copyfile(db,root / "before.duckdb")
            deploy_image(root,db)
            self.assertEqual(json.loads(run_sql(db,mounts,"select * from dp_feed.read_state").stdout),
                             [{"row_id":"7","is_read":"1"}])
            run_sql(db,mounts,"select id from dp_feed.front_page limit 0")
            denied = run_sql(db,mounts,"select id from dp_feed.front_page limit 1",check=False)
            self.assertIn("requires approval",denied.stderr)
            for other in ("dp_peer","dp_replacement"):
                mounts.write_text(json.dumps(dict(spec, ownerSchema=other)))
                denied = run_sql(db,mounts,"select id from dp_feed.front_page limit 0",check=False)
                self.assertIn("foreign REST mount",denied.stderr)
            mounts.write_text(json.dumps(dict(spec,rest={})))
            with self.assertRaises(RuntimeError):
                deploy_image(root,db)


    def test_move_redeploy_rollback_and_foreign_hook(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            project = root / "second"
            state = manage.bind_instance(project, root / "work", "test", "second")
            compiled = state / "compiled"
            (compiled / "duckdb").mkdir(parents=True)
            owners = ["first", "second"]
            (compiled / "resources.json").write_text(json.dumps([
                {"id": name, "path": str(root / name)} for name in owners
            ]))
            for owner in owners:
                (root / owner).mkdir()
                (root / owner / "index.json").write_text(json.dumps({"id": owner}))
            roots = manage.application_storage(project, state, compiled, "second", register=True)
            legacy = {}
            for owner in owners:
                resource = root / owner
                folder = resource / "dbt"
                models = folder / "models"
                models.mkdir(parents=True)
                for name in ("models/read_events.sql",
                             "models/read_journal.sql","models/read_state.sql"):
                    shutil.copyfile(HACKER_NEWS / "dbt" / name, folder / name)
                old = roots[owner] / "duckdb/old.duckdb"
                deploy_resource(resource, old, driver="duckdb")
                subprocess.run([os.environ["DUCKDB"], "-no-agent","-init",os.devnull,old,"-c",
                    f"insert into read_events(uuid,created_at,id,is_read) values ('{owner}','same','q',1);"
                    "select nextval('read_revision')"], check=True, capture_output=True)
                legacy[old] = old.read_bytes()
                spec = {"managed":True, "ownerSchema":"dp_"+owner, "legacyPath":old.name,
                        "storage":{"driver":"duckdb","path":"project.duckdb"},
                        "journals":{owner:{"table":"read_events","columns":["id","is_read"]}}}
                (compiled / "duckdb" / (owner+".json")).write_text(json.dumps(spec))
                shutil.copytree(folder, compiled / "duckdb-dbt" / owner / "dbt")
            models = compiled / "duckdb-dbt/second/dbt/models"
            (models / "paired.sql").write_text("select a.uuid x, b.uuid y from dp_first.read_events a "
                                                "join {{ ref('read_events') }} b using(id)")
            with patch.object(manage, "run",side_effect=local_dbt):
                db = manage.migrate_duckdb(project,state,{})
                def sql(statement):
                    return json.loads(subprocess.check_output([os.environ["DUCKDB"], "-no-agent","-json",
                        "-init",os.devnull,db,"-c",statement]))
                self.assertEqual(sql("select * from dp_second.paired"), [{"x":"first","y":"second"}])
                self.assertEqual(sql("select * from dp_first.read_state"), [{"row_id":"q","is_read":"1"}])
                manage.migrate_duckdb(project,state,{},rollback=True)
                self.assertFalse(db.exists())
                self.assertEqual({p:p.read_bytes() for p in legacy},legacy)
                manage.migrate_duckdb(project,state,{})
                manage.deploy_duckdb(project,state,{}, {})
                for owner in owners:
                    self.assertEqual(sql(f"insert into dp_{owner}.read_events(uuid,created_at,id,is_read) "
                                         "values ('next','later','q',0) returning event_order"),[{"event_order":3}])
                before = db.read_bytes()
                (models / "bad.sql").write_text(
                    """{{ config(pre_hook="delete from dp_first.read_events") }} select 1 as id""")
                with self.assertRaisesRegex(RuntimeError,"protected"):
                    manage.deploy_duckdb(project,state,{}, {})
                self.assertEqual(db.read_bytes(),before)
                with self.assertRaisesRegex(ValueError,"changed"):
                    manage.migrate_duckdb(project,state,{},rollback=True)

    def test_final_binding_validation(self):
        script = """
import duckdb
from dbt_storage import validate_views, validate_bindings
with duckdb.connect() as con:
    con.execute("create schema dp_client; create schema dp_provider;"
                "create view dp_provider.published as select 1 as x;"
                "create view dp_client.reading as select x from dp_provider.published")
    validate_views(con, 'dp_client')
    validate_bindings(con, [{'ownerSchema':'dp_client'}, {'ownerSchema':'dp_provider'}])
    try:
        validate_bindings(con, [{'ownerSchema':'dp_client'}])
    except ValueError:
        pass
    else:
        raise AssertionError('absent provider silently satisfied by retained view')
    con.execute("create or replace view dp_provider.published as select 1 as y")
    try:
        validate_views(con, 'dp_client')
    except duckdb.BinderException:
        pass
    else:
        raise AssertionError('stale peer binding')
"""
        subprocess.run([Path(os.environ["DATAPATH_DUCKDB_DBT"]).with_name("python"),"-c",script],
                       cwd=Path(manage.__file__).parent, check=True)

    def test_post_build_guards(self):
        # The dbt virtualenv contains the same DuckDB Python engine as the image.
        script = """
import duckdb
from dbt_storage import validate_project
for violation in ['foreign view','macro','coercion','sequence','bad order']:
    with duckdb.connect() as c:
        spec = dict(ownerSchema='dp_b',journals={})
        c.execute("create schema dp_b; create schema dp_a; attach ':memory:' as previous; create schema previous.dp_a")
        legacy = violation in ('coercion','bad order')
        if violation == 'foreign view':
            c.execute("create view dp_a.x as select 1; comment on view dp_a.x is 'datapath:restMount:dp_b'")
        elif violation == 'macro':
            c.execute("create macro dp_a.f() as 2; create macro previous.dp_a.f() as 1")
        elif violation == 'sequence':
            c.execute("create sequence dp_a.rev; create sequence previous.dp_a.rev;"
                      "create table dp_b.x(n bigint default nextval('dp_a.rev'))")
        else:
            c.execute("attach ':memory:' as legacy; create sequence legacy.main.rev; create sequence dp_b.rev")
            dtype = 'double' if violation == 'coercion' else 'bigint'
            c.execute("create table legacy.main.events(event_order bigint default nextval('legacy.main.rev'));"
                      f"create table dp_b.events(event_order {dtype} default nextval('dp_b.rev'));"
                      "insert into legacy.main.events values (9007199254740993);"
                      "insert into dp_b.events select * from legacy.main.events")
            spec['journals']={'x':{'table':'events'}}
        try:
            validate_project(c,spec,True,legacy)
        except ValueError as exc:
            if violation == 'coercion':
                assert 'column' in str(exc), exc
            if violation == 'bad order':
                assert 'order' in str(exc), exc
        else:
            raise AssertionError(violation)
"""
        subprocess.run([Path(os.environ["DATAPATH_DUCKDB_DBT"]).with_name("python"),"-c",script],
                       cwd=Path(manage.__file__).parent, check=True)
