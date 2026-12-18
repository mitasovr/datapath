"""Resolve static Airbyte declarations for validation and offline compilation."""
import hashlib
import json
import re


NAME = re.compile(r"[a-z][a-z0-9_]*")
FILE = re.compile(r"connectors/[a-z][a-z0-9_]*[.]ya?ml")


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
        if not isinstance(spec, dict) or set(spec) != {"file"}:
            raise ValueError(f"Connector {name} requires only file")
        path = spec["file"]
        if not isinstance(path, str) or not FILE.fullmatch(path):
            raise ValueError(f"Invalid connector file for {name}")
        file = root.resolve() / path
        if file.resolve() != file or not file.is_file() or file.stat().st_size > 800_000:
            raise ValueError(f"Expected regular connector file within size limit: {path}")
        manifests[name] = file.read_text(encoding="utf-8")
        if not manifests[name].strip():
            raise ValueError(f"Empty connector: {path}")
        if checked is not None:
            checked.add(file)
    result = {}
    for name, spec in index["connections"].items():
        if not isinstance(spec, dict) or set(spec) != {"connector", "destination"}:
            raise ValueError(f"Connection {name} requires only connector and destination")
        connector, dest = spec["connector"], spec["destination"]
        if not isinstance(connector, str) or connector not in manifests:
            raise ValueError(f"Unknown connector for {name}")
        if not isinstance(dest, str) or not NAME.fullmatch(dest) or dest.startswith("sqlite_"):
            raise ValueError(f"Invalid destination for {name}")
        manifest = manifests[connector]
        revision = hashlib.sha256(json.dumps([connector, manifest, dest, index["storage"]["path"]]).encode()).hexdigest()
        result[name] = {**spec, "manifest": manifest, "revision": revision}
    return result
