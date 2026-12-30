"""Deploy a resource's dbt project to its configured database."""
import json
import os
import re
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile


PACKAGES = Path(__file__).resolve().parents[1] / "dbt_packages"


def add_mounts(project, registry):
    """Add an offline on-run-start hook only to dbt's disposable project."""
    spec = json.loads(Path(registry).read_text())
    mounts = spec.get("rest", {})
    owner = spec.get("ownerSchema")
    if owner and not re.fullmatch("dp_[a-z][a-z0-9_]*", owner):
        raise ValueError("Invalid REST owner")
    prefix = owner + "." if owner else ""
    marker = "datapath:restMount" + (":" + owner if owner else "")
    hooks = []
    for entry in mounts.values():
        schema = entry["schema"]
        for table in entry["spec"]["tables"]:
            if not all(re.fullmatch("[a-z][a-z0-9_]*", x) for x in (schema, table)):
                raise ValueError("Invalid REST relation")
            name = f'"{schema}"."{table}"'
            hooks.extend([
                f'create schema if not exists "{schema}"',
                f"create view {name} as select * from rest_scan('{prefix}{schema}.{table}')",
                f"comment on view {name} is '{marker}'",
            ])
    # Only replace our own views. A collision with a user relation fails the
    # staged deployment. Dropping obsolete mounts prevents stale aliases.
    macro = project / "macros" / "datapath_rest_mounts.sql"
    macro.parent.mkdir(exist_ok=True)
    with macro.open("x") as stream:
        stream.write("""{% macro datapath_rest_mounts() %}
{% if execute %}
  {% set previous = run_query("select schema_name, view_name from duckdb_views()
      where database_name = current_database() and comment = '__MARKER__'
      and regexp_full_match(schema_name, '[a-z][a-z0-9_]*')
      and regexp_full_match(view_name, '[a-z][a-z0-9_]*')") %}
  {% for schema, name in previous.rows %}
    {% do run_query('drop view ' ~ adapter.quote(schema) ~ '.' ~ adapter.quote(name)) %}
  {% endfor %}
""".replace("__MARKER__", marker))
        for sql in hooks:
            stream.write("{% do run_query(" + json.dumps(sql) + ") %}\n")
        stream.write("{% endif %}\nselect 1\n{% endmacro %}\n")
    path = project / "dbt_project.yml"
    text = path.read_text()
    hook = """  - "{{ datapath_rest_mounts() }}"\n"""
    if re.search(r"(?m)^on-run-start:", text):
        match = re.search(r"(?m)^on-run-start:[ \t]*\n(?P<indent> *)-", text)
        if not match:
            raise ValueError("Use a block list for dbt on-run-start with REST mounts")
        pos = match.start("indent")
        text = text[:pos] + match["indent"] + hook.lstrip() + text[pos:]
    else:
        text += "\non-run-start:\n" + hook
    path.write_text(text)


def dbt_executable():
    search_path = os.pathsep.join([os.environ.get("PATH", ""), str(Path.home() / ".local/bin")])
    return shutil.which(os.environ.get("DATAPATH_DBT", "dbt"), path=search_path)


def deploy_resource(resource, database, *, attachments=None, selector=None, variables=None, driver="sqlite", duckdb_extension=None, schema="main"):
    source = resource / "dbt"
    if driver != "duckdb" and not (source / "dbt_project.yml").is_file():
        raise ValueError(f"Resource {resource} requires dbt/dbt_project.yml")
    if driver == "duckdb":
        dbt = shutil.which(os.environ.get("DATAPATH_DUCKDB_DBT", "dbt"))
        if not dbt:
            raise RuntimeError("DuckDB deployment requires dbt-duckdb. Set DATAPATH_DUCKDB_DBT.")
    else:
        dbt = dbt_executable()
    if not dbt:
        raise RuntimeError("SQLite deployment requires dbt-sqlite. Install dbt-sqlite or set DATAPATH_DBT.")
    database.parent.mkdir(parents=True, exist_ok=True)
    environment = {**os.environ, "DATAPATH_DBT_PACKAGES_ROOT": str(PACKAGES),
                   "DBT_SEND_ANONYMOUS_USAGE_STATS": "false"}
    with tempfile.TemporaryDirectory(prefix="datapath-dbt-") as directory:
        work = Path(directory)
        project = work / "project"
        shutil.copytree(source, project, ignore=shutil.ignore_patterns("target", "logs", "dbt_packages"))
        if driver == "duckdb":
            config = project / "dbt_project.yml"
            if not config.exists():
                # Direct offline builds have no compiled snapshot.
                name = schema.removeprefix("dp_") if schema != "main" else "datapath_resource"
                config.write_text(f"name: {name}\nprofile: datapath_duckdb\nconfig-version: 2\nseeds: {{+fast: false}}\n")
            packages = project / "packages.yml"
            if not packages.exists():
                packages.write_text('packages:\n  - local: "{{ env_var(\'DATAPATH_DBT_PACKAGES_ROOT\') }}/datapath_browse"\n')
            profile = {"type": "duckdb", "threads": 1, "schema": schema, "path": str(database.resolve()),
                       "settings": {"enable_external_access": False}}
            if schema != "main":
                profile["settings"]["schema"] = schema
                add_mounts(project, resource / "mounts.json")
            elif duckdb_extension and environment.get("REST_MOUNTS"):
                add_mounts(project, environment["REST_MOUNTS"])
            if duckdb_extension:
                profile["config_options"] = {"allow_unsigned_extensions": True, "extension_directory": directory}
                profile["extensions"] = [str(duckdb_extension.resolve())]
            # Keep dbt plugin discovery out of the host SQLite adapter and scripts.
            environment.pop("PYTHONPATH", None)
        else:
            schemas = {"main": str(database.resolve())}
            for name, path in (attachments or {}).items():
                schemas[name] = path.resolve().as_uri() + "?mode=ro"
            profile = {"type": "sqlite", "threads": 1, "database": "database", "schema": "main",
                       "schemas_and_paths": schemas, "schema_directory": directory}
        (work / "profiles.yml").write_text(json.dumps({
            "datapath_" + profile["type"]: {"target": "local", "outputs": {"local": profile}}
        }))
        for action in ("deps", "build" if selector or driver == "duckdb" else "run"):
            entrypoint = [dbt]
            if (attachments or variables) and action != "deps":
                with Path(dbt).open() as executable:
                    shebang = executable.readline().strip()
                if not shebang.startswith("#!"):
                    raise RuntimeError("SQLite attachments require a Python dbt entrypoint")
                entrypoint = [*shlex.split(shebang[2:]), str(Path(__file__).with_name("dbt_sqlite_uri.py"))]
            command = [*entrypoint, "--quiet", action, "--project-dir", str(project),
                       "--profiles-dir", directory]
            if action == "build" and selector:
                command.extend(["--select", selector])
            if action != "deps" and (attachments or variables):
                vars_path = work / "vars.json"
                vars_path.write_text(json.dumps({
                    **(variables or {}), "datapath_attachments": sorted(attachments or {}),
                    "datapath_deploy": selector is None,
                }))
                command.extend(["--vars-file", str(vars_path)])
            result = subprocess.run(command, cwd=project, env=environment,
                                    capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError(f"dbt {action} failed for {resource.name} ({database}):\n"
                                   + result.stdout + result.stderr)


def quoted(name):
    return '"' + name.replace('"', '""') + '"'


def attach_snapshot(con, path, alias):
    location = str(path).replace("'", "''")
    con.execute(f"attach '{location}' as {alias} (read_only)")


def check_columns(con, left, right):
    # EXCEPT alone can silently coerce two distinct large integers to one double.
    def columns(ref):
        return [row[:3] for row in con.execute(f"describe {ref}").fetchall()]
    if columns(left) != columns(right):
        raise ValueError(f"Changed protected column names, types or nullability in {left}")


def same_rows(con, left, right):
    check_columns(con, left, right)
    # Preserve relative insertion order as well as IDs, timestamps and NULLs.
    projection = "select row_number() over (order by rowid), * from "
    for a, b in ((left, right), (right, left)):
        if con.execute(f"({projection}{a} except all {projection}{b}) limit 1").fetchone():
            raise ValueError(f"Changed protected rows in {left}")


def sequences(con, catalog):
    return con.execute("""
        select schema_name, sequence_name, start_value, increment_by, min_value, max_value, cycle
        from duckdb_sequences() where database_name=? order by 1,2
    """, [catalog]).fetchall()


def protected(con, catalog, owner, journals, mounts):
    """Inventory the objects this dbt project is not allowed to replace."""
    result = {}
    marker = "datapath:restMount:" + owner
    for kind, function in (("table", "duckdb_tables"), ("view", "duckdb_views"), ("index", "duckdb_indexes")):
        rows = con.execute(f"""
            select schema_name, {kind}_name, sql, comment from {function}()
            where database_name=?
        """, [catalog]).fetchall()
        for schema, name, sql, comment in rows:
            if schema == owner and name not in journals:
                continue
            if kind == "view" and comment == marker:
                token = f"rest_scan('{owner}.{schema}.{name}')"
                if token not in sql or (catalog != "previous" and (schema, name) not in mounts):
                    raise ValueError("Invalid protected REST mount")
                continue
            result[kind, schema, name] = (sql, comment)
    for schema, name, *settings in con.execute("""
        select schema_name, function_name, function_type, parameters, macro_definition
        from duckdb_functions() where database_name=? and not internal
    """, [catalog]).fetchall():
        if schema != owner:
            result["function", schema, name] = settings
    for schema, name, *settings in sequences(con, catalog):
        result["sequence", schema, name] = settings
    return result


def validate_project(con, spec, before, legacy):
    owner = spec["ownerSchema"]
    tables = {j["table"] for j in spec["journals"].values()}
    catalog = con.execute("select current_database()").fetchone()[0]
    mounts = {(entry["schema"], name) for entry in spec.get("rest", {}).values()
              for name in entry["spec"]["tables"]}
    # A changed declaration cannot silently unprotect an existing journal.
    retained = {name for name, in con.execute("""
        select table_name from duckdb_columns()
        where database_name='previous' and schema_name=? and column_name in ('uuid','created_at','event_order')
        and table_name in (select table_name from duckdb_tables()
                           where database_name='previous' and schema_name=?)
        group by table_name having count(*)=3
    """, [owner, owner]).fetchall()} if before else set()
    old = protected(con, "previous", owner, tables | retained, mounts) if before else {}
    new = protected(con, catalog, owner, tables | retained, mounts)
    for key in old.keys() | new.keys():
        kind, schema, name = key
        if key not in old and schema == owner and kind in ("table", "sequence"):
            continue
        if old.get(key) != new.get(key):
            raise ValueError(f"Changed protected {kind} {schema}.{name}")
        if kind == "table":
            ref = f"{quoted(schema)}.{quoted(name)}"
            same_rows(con, ref, "previous." + ref)
    for table in tables:
        ref = f"{quoted(owner)}.{quoted(table)}"
        if ("table", owner, table) not in new:
            raise ValueError(f"Missing journal {ref}")
        if legacy:
            same_rows(con, ref, "legacy.main." + quoted(table))
        elif ("table", owner, table) not in old and con.execute(f"from {ref} limit 1").fetchone():
            raise ValueError(f"New protected journal must be empty: {ref}")
        default = con.execute("""
            select column_default from duckdb_columns() where database_name=current_database()
            and schema_name=? and table_name=? and column_name='event_order'
        """, [owner, table]).fetchone()
        match = re.fullmatch(r"nextval\('(?:([a-z0-9_]+)\.)?([a-z0-9_]+)'\)", default[0] or "") if default else None
        starts = {name: start for schema, name, start, *_ in sequences(con, catalog) if schema == owner}
        if not match or match[1] not in (None, owner) or match[2] not in starts:
            raise ValueError(f"Invalid event_order sequence for {ref}")
        count, distinct, maximum = con.execute(
            f"select count(*), count(distinct event_order), max(event_order) from {ref}").fetchone()
        if count != distinct or (maximum is not None and maximum >= starts[match[2]]):
            raise ValueError(f"Invalid event_order continuity in {ref}")
    if con.execute("""
        select 1 from duckdb_dependencies() d
        join duckdb_sequences() s on s.sequence_oid=d.objid
        join duckdb_tables() t on t.table_oid=d.refobjid
        where s.database_name=current_database() and t.database_name=current_database()
        and t.schema_name=? and s.schema_name<>t.schema_name
    """, [owner]).fetchone():
        raise ValueError("Journal uses a foreign sequence")
    if legacy:
        expected = [(owner, *row[1:]) for row in sequences(con, "legacy")]
        if expected != [r for r in sequences(con, catalog) if r[0] == owner]:
            raise ValueError("Sequence continuity mismatch")
    validate_views(con, owner)


def validate_bindings(con, bindings):
    """Retained relations must not satisfy a missing project binding."""
    owners = {entry["ownerSchema"] for entry in bindings}
    mounts = {(mount["schema"], name): "datapath:restMount:" + entry["ownerSchema"]
              for entry in bindings for mount in entry.get("rest", {}).values()
              for name in mount["spec"]["tables"]}
    for schema, name, marker in con.execute("""
        select schema_name, table_name, null from duckdb_tables()
        where database_name=current_database() and not internal
        union all
        select schema_name, view_name, comment from duckdb_views()
        where database_name=current_database() and not internal
    """).fetchall():
        if schema not in owners and (not marker or mounts.get((schema, name)) != marker):
            raise ValueError(f"Unbound DuckDB relation {schema}.{name}. Reconcile retained data first.")


def validate_views(con, owner):
    for (name,) in con.execute("""
        select view_name from duckdb_views()
        where database_name=current_database() and schema_name=? and not internal
    """, [owner]).fetchall():
        con.execute(f"describe select * from {quoted(owner)}.{quoted(name)}")


def deploy_managed(resource, database, extension):
    """Run inside the offline dbt image. The host owns the lock and publishes the file."""
    import duckdb

    spec = json.loads((resource / "mounts.json").read_text())
    owner = spec["ownerSchema"]
    if not re.fullmatch("dp_[a-z][a-z0-9_]*", owner):
        raise ValueError("Invalid resource schema")
    before = resource / "before.duckdb"
    legacy = resource / "legacy.duckdb"
    tables = {j["table"] for j in spec["journals"].values()}
    with duckdb.connect(str(database)) as con:
        con.execute(f"create schema if not exists {quoted(owner)}")
        if legacy.exists():
            attach_snapshot(con, legacy, "legacy")
            actual = set(con.execute("""
                select schema_name, table_name from duckdb_tables() where database_name='legacy'
            """).fetchall())
            if actual != {("main", t) for t in tables}:
                raise ValueError("Unmapped or missing legacy tables. Reconcile before migration.")
            # In a closed checkpoint DuckDB reports the next value as start_value.
            # Do not infer this from MAX(event_order), which loses consumed gaps.
            for schema, name, start, step, low, high, cycle in sequences(con, "legacy"):
                if schema != "main" or (step, low, high, cycle) != (1, 1, 2**63 - 1, False):
                    raise ValueError("Unsupported legacy sequence")
                con.execute(f"create sequence {quoted(owner)}.{quoted(name)} start {start}")

    def build():
        deploy_resource(resource, database, driver="duckdb", schema=owner,
                        duckdb_extension=extension if spec.get("rest") else None)

    build()
    if legacy.exists():
        with duckdb.connect(str(database)) as con:
            attach_snapshot(con, legacy, "legacy")
            for table in sorted(tables):
                ref = f"{quoted(owner)}.{quoted(table)}"
                source = "legacy.main." + quoted(table)
                check_columns(con, ref, source)
                con.execute(f"insert into {ref} by name select * from {source} order by rowid")
        # Rebuild projections that depend on the imported data.
        build()
    checks = {file: json.loads(file.read_text()) for file in (resource / "validation").glob("*.json")}
    use_rest = bool(spec.get("rest")) or any(peer.get("rest") for peer in checks.values())
    with duckdb.connect(str(database), config={"allow_unsigned_extensions": use_rest}) as con:
        if before.exists():
            attach_snapshot(con, before, "previous")
        if legacy.exists():
            attach_snapshot(con, legacy, "legacy")
        if use_rest:
            con.execute("load '" + str(extension).replace("'", "''") + "'")
        con.execute("set enable_external_access=false")
        validate_project(con, spec, before.exists(), legacy.exists())
        if checks:
            validate_bindings(con, checks.values())
        for path, peer in checks.items():
            if use_rest:
                settings = json.dumps({"mounted": True, "manifest": str(path)}).replace("'", "''")
                con.execute(f"set session datapath_rest='{settings}'")
            validate_views(con, peer["ownerSchema"])
    (database.parent / ".validated").write_text("dbt-build:" + owner)


if __name__ == "__main__":
    deploy_managed(Path("/resource"), Path(sys.argv[1]), Path("/app/rest.duckdb_extension"))
