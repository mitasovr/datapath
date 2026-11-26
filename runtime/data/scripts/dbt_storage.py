"""Deploy a resource's dbt project to its configured SQLite database."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


PACKAGES = Path(__file__).resolve().parents[1] / "dbt_packages"


def dbt_executable():
    search_path = os.pathsep.join([os.environ.get("PATH", ""), str(Path.home() / ".local/bin")])
    return shutil.which(os.environ.get("DATAPATH_DBT", "dbt"), path=search_path)


def deploy_resource(resource, database):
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
        profile = {"type": "sqlite", "threads": 1, "database": "database", "schema": "main",
                   "schemas_and_paths": {"main": str(database.resolve())}, "schema_directory": directory}
        (work / "profiles.yml").write_text(json.dumps({
            "datapath_sqlite": {"target": "local", "outputs": {"local": profile}}
        }))
        for action in ("deps", "run"):
            result = subprocess.run([dbt, "--quiet", action, "--project-dir", str(project),
                                     "--profiles-dir", directory], cwd=project, env=environment,
                                    capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError(f"dbt {action} failed for {resource.name} ({database}):\n"
                                   + result.stdout + result.stderr)
