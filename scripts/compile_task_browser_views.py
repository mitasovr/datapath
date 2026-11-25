#!/usr/bin/env python3
"""Compile the task browser's dbt model into Datapath SQLite view SQL."""

import argparse
import json
import os
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
RESOURCE = ROOT / ".datapath/resources/main"
PACKAGES = ROOT / "runtime/data/dbt_packages"
MODEL = "browse_table"
HEADER = "-- Generated from the main resource dbt project and datapath_browse.\n"


def identifier(value):
    return '"' + value.replace('"', '""') + '"'


def initialize_schema(database):
    """Provide dbt the real column names without opening the task journal."""
    resource = json.loads((RESOURCE / "index.json").read_text())
    for path in resource["dataTypes"]:
        form = json.loads((RESOURCE / path).read_text())
        schema = json.loads((RESOURCE / form["schema"]).read_text())
        columns = ["uuid", "created_at", *(name for name in schema["properties"] if name != "type")]
        table = identifier(form["table"])
        names = ", ".join(identifier(name) for name in columns)
        database.execute(f"CREATE TABLE {table} ({names})")
    for view in resource["storage"]["views"]:
        if view["id"] != MODEL:
            name = identifier(view["id"])
            sql = (RESOURCE / view["file"]).read_text()
            database.execute(f"CREATE VIEW {name} AS {sql}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dbt", default=os.environ.get("DATAPATH_DBT", "dbt"),
                        help="SQLite dbt executable")
    parser.add_argument("--check", action="store_true", help="compare against the checked-in view SQL")
    args = parser.parse_args()
    env = {**os.environ, "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
           "DATAPATH_DBT_PACKAGES_ROOT": str(PACKAGES)}
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        project = work / "project"
        shutil.copytree(RESOURCE / "dbt", project)
        database = work / "compile.sqlite"
        with closing(sqlite3.connect(database)) as connection, connection:
            initialize_schema(connection)
        (work / "profiles.yml").write_text(json.dumps({
            "task_browser": {
                "target": "local",
                "outputs": {"local": {
                    "type": "sqlite", "threads": 1, "database": "database", "schema": "main",
                    "schemas_and_paths": {"main": str(database)},
                    "schema_directory": str(work),
                }},
            },
        }))
        flags = ["--project-dir", str(project), "--profiles-dir", str(work)]
        for command in (["deps", *flags], ["compile", *flags, "--select", MODEL]):
            result = subprocess.run(
                [args.dbt, "--quiet", *command], env=env, capture_output=True, text=True,
            )
            if result.returncode:
                parser.exit(result.returncode, result.stdout + result.stderr)

        filename = f"{MODEL}.sql"
        compiled = (project / "target/compiled/task_browser/models" / filename).read_text()
        target = RESOURCE / "storage" / filename
        content = HEADER + "\n".join(line.rstrip() for line in compiled.splitlines() if line.strip()) + "\n"
        if args.check:
            if target.read_text() != content:
                parser.exit(1, f"Compiled SQL differs from {target}.\n")
        else:
            target.write_text(content)


if __name__ == "__main__":
    main()
