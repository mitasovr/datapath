"""Compatibility shim for dbt-sqlite 1.10 attachment paths."""
from os import path
import sqlite3
import sys
from types import SimpleNamespace

from dbt.adapters.sqlite import connections
from dbt.cli.main import cli


def absolute_path(value):
    return value if value.startswith("file:") else path.abspath(value)


def connect(database):
    return sqlite3.connect(database, uri=True)


if __name__ == "__main__":
    # Scope the overrides to the adapter; dbt's other file handling is unchanged.
    connections.os = SimpleNamespace(path=SimpleNamespace(
        abspath=absolute_path, join=path.join, basename=path.basename,
    ))
    connections.sqlite3 = SimpleNamespace(
        connect=connect, Connection=sqlite3.Connection, Error=sqlite3.Error,
        DatabaseError=sqlite3.DatabaseError,
    )
    cli(sys.argv[1:])
