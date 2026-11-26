"""Build SQLite model fixtures for tests without touching project databases."""

from pathlib import Path
import re
import sqlite3
import tempfile
import unittest


from runtime.data.scripts.dbt_storage import dbt_executable, deploy_resource


def model_sql(resource, name):
    """Render a plain relational model for a unit test with substitute inputs."""
    sql = (resource / "dbt/models" / f"{name}.sql").read_text()
    sql = re.sub(r"^\{\{ config\([^\n]*\) \}\}\s*", "", sql)
    sql = re.sub(r"\{\{ (?:ref\(|source\('publication', )'(\w+)'\) \}\}", r'main."\1"', sql)
    if "{{" in sql or "{%" in sql:
        raise ValueError(f"{name} requires dbt to render")
    return sql


def model_views(resource):
    return {
        path.stem
        for path in (resource / "dbt/models").glob("*.sql")
        if path.read_text().startswith("{{ config(materialized='view') }}")
    }


def build_resource(test, resource):
    """Deploy a resource with dbt into a temporary database owned by the test."""
    if not dbt_executable():
        raise unittest.SkipTest("SQLite dbt is required for browser model tests")
    work = Path(test.enterContext(tempfile.TemporaryDirectory()))
    database = work / "resource.sqlite"
    deploy_resource(resource, database)
    connection = sqlite3.connect(database)
    test.addCleanup(connection.close)
    return connection
