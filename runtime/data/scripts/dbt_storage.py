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
    mounts = json.loads(Path(registry).read_text())["rest"]
    hooks = []
    for entry in mounts.values():
        schema = entry["schema"]
        for table in entry["spec"]["tables"]:
            if not all(re.fullmatch("[a-z][a-z0-9_]*", x) for x in (schema, table)):
                raise ValueError("Invalid REST relation")
            name = f'"{schema}"."{table}"'
            hooks.extend([
                f'create schema if not exists "{schema}"',
                f"create view {name} as select * from rest_scan('{schema}.{table}')",
                f"comment on view {name} is 'datapath:restMount'",
            ])
    # Only replace our own views. A collision with a user relation fails the
    # staged deployment. Dropping obsolete mounts prevents stale aliases.
    macro = project / "macros" / "datapath_rest_mounts.sql"
    macro.parent.mkdir(exist_ok=True)
    with macro.open("x") as stream:
        stream.write("""{% macro datapath_rest_mounts() %}
{% if execute %}
  {% set previous = run_query("select schema_name, view_name from duckdb_views()
      where database_name = current_database() and comment = 'datapath:restMount'
      and regexp_full_match(schema_name, '[a-z][a-z0-9_]*')
      and regexp_full_match(view_name, '[a-z][a-z0-9_]*')") %}
  {% for schema, name in previous.rows %}
    {% do run_query('drop view ' ~ adapter.quote(schema) ~ '.' ~ adapter.quote(name)) %}
  {% endfor %}
""")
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


def deploy_resource(resource, database, *, attachments=None, selector=None, variables=None, driver="sqlite", duckdb_extension=None):
    source = resource / "dbt"
    if not (source / "dbt_project.yml").is_file():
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
            profile = {"type": "duckdb", "threads": 1, "schema": "main", "path": str(database.resolve()),
                       "settings": {"enable_external_access": False}}
            if duckdb_extension and environment.get("REST_MOUNTS"):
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
        for action in ("deps", "build" if selector else "run"):
            entrypoint = [dbt]
            if (attachments or variables) and action != "deps":
                with Path(dbt).open() as executable:
                    shebang = executable.readline().strip()
                if not shebang.startswith("#!"):
                    raise RuntimeError("SQLite attachments require a Python dbt entrypoint")
                entrypoint = [*shlex.split(shebang[2:]), str(Path(__file__).with_name("dbt_sqlite_uri.py"))]
            command = [*entrypoint, "--quiet", action, "--project-dir", str(project),
                       "--profiles-dir", directory]
            if action == "build":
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


if __name__ == "__main__":
    extension = Path("/app/rest.duckdb_extension") if os.environ.get("REST_MOUNTS") else None
    deploy_resource(Path("/resource"), Path(sys.argv[1]), driver="duckdb", duckdb_extension=extension)
