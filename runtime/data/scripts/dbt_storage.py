"""Deploy a resource's dbt project to its configured SQLite database."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile


PACKAGES = Path(__file__).resolve().parents[1] / "dbt_packages"


def dbt_executable():
    search_path = os.pathsep.join([os.environ.get("PATH", ""), str(Path.home() / ".local/bin")])
    return shutil.which(os.environ.get("DATAPATH_DBT", "dbt"), path=search_path)


def deploy_resource(resource, database, *, attachments=None, selector=None, variables=None):
    source = resource / "dbt"
    if not (source / "dbt_project.yml").is_file():
        raise ValueError(f"SQLite resource {resource} requires dbt/dbt_project.yml")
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
        schemas = {"main": str(database.resolve())}
        for name, path in (attachments or {}).items():
            schemas[name] = path.resolve().as_uri() + "?mode=ro"
        profile = {"type": "sqlite", "threads": 1, "database": "database", "schema": "main",
                   "schemas_and_paths": schemas, "schema_directory": directory}
        (work / "profiles.yml").write_text(json.dumps({
            "datapath_sqlite": {"target": "local", "outputs": {"local": profile}}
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
