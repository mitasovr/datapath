"""Activate trusted local releases on the bound instance, without a candidate."""
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import subprocess
import sys

import manage
from resource_package import Problem


def require_healthy(store):
    result = subprocess.run([
        sys.executable, str(Path(__file__).with_name("datapath.py")),
        "status", "--instance", store.instance, "--json",
    ], capture_output=True, text=True, timeout=30)
    if result.returncode or not json.loads(result.stdout).get("endpoint_healthy"):
        raise Problem(409, "Instance must be healthy before activation")


def databases(store, compiled, project):
    roots = manage.resource_data_roots(project, store.state)
    return manage.storage_databases(compiled, roots)


def validate_backend(store, candidate, view, key):
    """Compare actual deployment paths, including project-relative data roots."""
    old = databases(store, store.active, store.project)
    new = databases(store, candidate, view)
    if len({db.path for db in new.values()}) != len(new):
        raise Problem(409, "Database storage is already assigned")
    # Keep one physical snapshot, but apply the existing reconciliation
    # checks to the logical owner even when its peers share the database.
    for compiled, entries in ((store.active, old), (candidate, new)):
        registry = compiled / "duckdb" / (key + ".json")
        if registry.is_file() and manage.managed_duckdb(json.loads(registry.read_text())):
            entries[key] = entries["@project"]
    if key in new:
        if key in old and (new[key].path, new[key].driver) != (old[key].path, old[key].driver):
            raise Problem(409, "Changing an existing database path requires migration")
        if key not in old and new[key].path.exists():
            raise Problem(409, "Retained database requires explicit reconciliation")
    if key in old and key not in new and (candidate / "frontend/resources" / (key + ".json")).exists():
        raise Problem(409, "Removing storage requires explicit migration")
    return {db.path: db.driver for entries in (new, old) for db in entries.values()}


@contextmanager
def activation(store, paths):
    """Surround the project transaction so recovery sees the previous manifest."""
    if paths is None:
        yield None
        return
    require_healthy(store)
    state, instance = store.state, store.instance
    backup = state / "management-recovery"
    backup.mkdir(mode=0o700)
    snapshots = {}
    published = {}
    attempted = False

    def start():
        nonlocal attempted
        attempted = True
        manage.start_runtime(store.project, state, instance, compile=False, published=published)

    try:
        manage.stop_runtime(state, instance)
        for i, db in enumerate(sorted(paths)):
            snapshot = None
            if db.exists():
                snapshot = backup / f"{i}.sqlite"
                manage.backup_database(db, snapshot, paths[db])
            snapshots[db] = (paths[db], snapshot)
        (backup / "databases.json").write_text(json.dumps({
            str(db): file.name if file else None for db, (_, file) in snapshots.items()
        }))
        yield start
    except Exception as error:
        try:
            if attempted:
                manage.stop_runtime(state, instance)
                manage.restore_promotion_databases(snapshots, published)
            if (backup / "previous").exists():
                manage.remove_tree(store.active)
                (backup / "previous").rename(store.active)
            manage.start_runtime(store.project, state, instance, compile=False)
        except Exception as recovery_error:
            raise Problem(503, "Recovery incomplete. Inspect management-recovery before further writes") from recovery_error
        shutil.rmtree(backup, ignore_errors=True)
        raise Problem(500, "Backend activation failed. Previous revision restored") from error
    shutil.rmtree(backup, ignore_errors=True)


def activate_compiled(store, candidate, start):
    backup = store.state / "management-recovery"
    shutil.copytree(candidate, backup / "next")
    store.active.rename(backup / "previous")
    (backup / "next").rename(store.active)
    start()
