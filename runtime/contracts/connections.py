"""Resolve static Airbyte declarations for validation and offline compilation."""
import hashlib
import json
import re

from .configured_catalog import CATALOG, load_catalog

if __package__ == "runtime.contracts":
    from runtime.connectors import source_name
else:
    from connectors import source_name


NAME = re.compile(r"[a-z][a-z0-9_]*")
FILE = re.compile(r"connectors/[a-z][a-z0-9_]*[.]ya?ml")


def declaration(root, path, checked):
    file = root.resolve() / path
    limit = 800_000
    if file.resolve() != file or not file.is_file() or file.stat().st_size > limit:
        raise ValueError(f"Expected regular declaration file within size limit: {path}")
    text = file.read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError(f"Empty declaration: {path}")
    if checked is not None:
        checked.add(file)
    return text


def bindings(root, index, checked=None):
    if not {"connectors", "connections"}.intersection(index):
        return {}
    if not index.get("eventSource") or not isinstance(index.get("storage"), dict) or not index["storage"].get("path"):
        raise ValueError("Airbyte connections require storage and eventSource")
    for field in ("connectors", "connections"):
        entries = index.get(field)
        if not isinstance(entries, dict) or not entries or not all(NAME.fullmatch(k) for k in entries):
            raise ValueError(f"{field} must be a non-empty map of lowercase identifiers")
    manifests = {}
    for name, spec in index["connectors"].items():
        if isinstance(spec, dict) and "type" in spec:
            source_name(spec)
            manifests[name] = spec
            continue
        if not isinstance(spec, dict) or set(spec) != {"file"}:
            raise ValueError(f"Connector {name} requires only file")
        path = spec["file"]
        if not isinstance(path, str) or not FILE.fullmatch(path):
            raise ValueError(f"Invalid connector file for {name}")
        manifests[name] = declaration(root, path, checked)
    result = {}
    for name, spec in index["connections"].items():
        if (not isinstance(spec, dict) or set(spec) - {"config"} != {"connector", "destination", "configuredCatalog"}
                or not isinstance(spec.get("config", {}), dict)):
            raise ValueError(f"Connection {name} requires connector, configuredCatalog, destination and optional object config")
        connector, dest = spec["connector"], spec["destination"]
        if not isinstance(connector, str) or connector not in manifests:
            raise ValueError(f"Unknown connector for {name}")
        if not isinstance(dest, str) or not NAME.fullmatch(dest) or dest.startswith("sqlite_"):
            raise ValueError(f"Invalid destination for {name}")
        manifest = manifests[connector]
        path = spec["configuredCatalog"]
        if not isinstance(path, str) or not CATALOG.fullmatch(path):
            raise ValueError(f"Expected catalogs/<name>.json or YAML for {name}")
        catalog = load_catalog(path, declaration(root, path, checked))
        revision = hashlib.sha256(json.dumps(
            [connector, manifest, catalog, dest, index["storage"]["path"]]).encode()).hexdigest()
        result[name] = {**spec, "manifest": manifest, "configuredCatalog": catalog, "revision": revision}
    return result


def duckdb_storage(index):
    """Validate DuckDB storage shared by the CLI and compiler."""
    storage = index.get("storage")
    if not isinstance(storage, dict) or storage.get("driver") != "duckdb":
        return False
    if {"eventSource", "triggers", "connectors", "connections"}.intersection(index):
        raise ValueError("DuckDB resources do not support sync or triggers")
    if storage == {"driver": "duckdb", "manifest": "rest.yaml"} and "dataTypes" not in index:
        return True
    if {"restConnectors","restConnections"}.intersection(index) or "restMounts" in storage:
        if (set(storage) != {"driver", "path", "restMounts"}
                or not isinstance(storage["path"], str)
                or not re.fullmatch(r"[a-zA-Z0-9_-]+[.]duckdb", storage["path"])
                or not isinstance(storage["restMounts"], list) or not storage["restMounts"]
                or not index.get("restConnectors") or not index.get("restConnections")):
            raise ValueError("REST mounts require a managed DuckDB file, connectors and connections")
        if "dataTypes" not in index:
            return True
        storage = {k:v for k,v in storage.items() if k != "restMounts"}
    if "dataTypes" in index:
        if (set(storage) - {"driver", "path"}
                or not isinstance(storage.get("path"), str)
                or not re.fullmatch(r"[a-zA-Z0-9_-]+[.]duckdb", storage["path"])):
            raise ValueError("A DuckDB journal requires a local .duckdb file")
        types = index.get("dataTypes")
        if (("hasura" in index and not index["hasura"]) or not isinstance(types, list) or not types
                or any(not isinstance(item, dict) or "writeCheck" in item for item in types)):
            raise ValueError("A DuckDB journal needs form types without writeCheck")
        return True
    if (set(storage) == {"driver", "path"} and isinstance(storage["path"], str)
            and re.fullmatch(r"[a-zA-Z0-9_-]+[.]duckdb", storage["path"])):
        return True
    raise ValueError("DuckDB storage requires a local .duckdb filename")
