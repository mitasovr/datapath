"""Dependency-free declaration checks for the packaged source."""
import re
from pathlib import Path

IDENTIFIER = re.compile(r"[a-z][a-z0-9_]*")
TYPES = {"integer", "number", "string", "boolean", "null"}


def validate_entry(entry):
    if (not isinstance(entry, dict) or set(entry) != {"stream", "sync_mode", "destination_sync_mode"}
            or entry["sync_mode"] != "full_refresh" or entry["destination_sync_mode"] != "append"):
        raise ValueError("SQLite snapshots require full_refresh and append")
    stream = entry["stream"]
    if (not isinstance(stream, dict)
            or set(stream) - {"name", "namespace", "json_schema", "supported_sync_modes"}
            or stream.get("namespace") not in (None, "main")
            or stream.get("supported_sync_modes") != ["full_refresh"]):
        raise ValueError("Expected SQLite main stream supporting full_refresh")
    name = stream.get("name")
    if not isinstance(name, str) or not IDENTIFIER.fullmatch(name) or name.startswith("sqlite_"):
        raise ValueError("Invalid SQLite table name")
    schema = stream.get("json_schema")
    if (not isinstance(schema, dict) or set(schema) != {"type", "properties"}
            or schema["type"] != "object" or not isinstance(schema["properties"], dict)
            or not schema["properties"]):
        raise ValueError("Expected nonempty SQLite object properties")
    for field, column in schema["properties"].items():
        if (not isinstance(field, str) or not IDENTIFIER.fullmatch(field)
                or not isinstance(column, dict) or set(column) != {"type"}):
            raise ValueError("Invalid SQLite column declaration")
        kind = column["type"]
        kinds = kind if isinstance(kind, list) else [kind]
        if (not kinds or not all(isinstance(k, str) and k in TYPES for k in kinds)
                or len(set(kinds)) != len(kinds)):
            raise ValueError("Expected scalar JSON types for SQLite columns")
    return name


def prepare_config(config):
    """Expand the host home before PyAirbyte enters its temporary HOME."""
    if set(config) != {"path"} or not isinstance(config["path"], str):
        raise ValueError("Expected a SQLite path")
    raw = config["path"]
    path = Path(raw).expanduser() if raw.startswith("~/") else Path(raw)
    if not path.is_absolute():
        raise ValueError("Expected an absolute SQLite path")
    return {"path": str(path)}, [path]


CONNECTION_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["path"],
    "properties": {
        "path": {"type": "string", "minLength": 1, "airbyte_secret": True},
    },
}
