"""Portable package metadata shared by the graph check and resource loaders."""

import json
from pathlib import Path
import re

from .connections import NAME
from .worker_ui import validate_ui


_SCHEMA = json.loads((Path(__file__).parent / "schemas/resource.schema.json").read_text())
EXACT_VERSION = re.compile(_SCHEMA["$defs"]["exactVersion"]["pattern"])
RESOURCE_FIELDS = frozenset(_SCHEMA["properties"])


def validate_package(index, *, check_ui=True):
    if not isinstance(index, dict):
        raise ValueError("Resource manifest must be an object")
    if "storage" in index and (not isinstance(index["storage"], dict) or index["storage"].get("driver") != "sqlite"):
        raise ValueError("Only SQLite uses explicit storage. Remove storage for managed DuckDB.")
    if type(index.get("manifestVersion")) is not int or index["manifestVersion"] != 1:
        raise ValueError("manifestVersion must be the integer 1")
    if not isinstance(index.get("id"), str) or not NAME.fullmatch(index["id"]):
        raise ValueError("Package id must be a lowercase resource identifier")
    dependencies = index.get("dependencies", {})
    if not isinstance(dependencies, dict):
        raise ValueError("Resource manifest has unsupported fields: dependencies must map IDs to exact versions")
    version = index.get("version")
    if not isinstance(version, str) or not EXACT_VERSION.fullmatch(version):
        raise ValueError("version must be an exact SemVer string")
    for name, pin in dependencies.items():
        if not NAME.fullmatch(name) or not isinstance(pin, str) or not EXACT_VERSION.fullmatch(pin):
            raise ValueError(f"Invalid dependencies entry {name!r}: expected a lowercase ID and exact SemVer")
    if check_ui and "ui" in index:
        validate_ui(index["ui"])
