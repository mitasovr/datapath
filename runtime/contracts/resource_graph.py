"""Resolve a local package graph without loading assets or creating a project."""

from collections import deque
from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path

from .configured_catalog import unique
from .connections import NAME, duckdb_storage
from .resource_manifest import RESOURCE_FIELDS, validate_package
from .rest import rest_declarations


def read_catalog(directory: Path):
    """Keep local release discovery separate from requirement resolution."""
    if not directory.is_dir():
        raise ValueError(f"Expected a resource catalog directory: {directory}")
    catalog = {}
    for path in sorted(directory.glob("*/index.json")):
        try:
            index = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
        except (ValueError, OSError) as exc:
            raise ValueError(f"Cannot read {path}: {exc}") from exc
        name = index.get("id") if isinstance(index, dict) else None
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError(f"Invalid resource id in {path}")
        if name in catalog:
            raise ValueError(f"Duplicate resource id {name}: {catalog[name][0]} and {path}")
        catalog[name] = (path, index)
    return catalog


def resolve_graph(directory: Path, root: str):
    catalog = read_catalog(directory.expanduser())
    if root not in catalog:
        raise ValueError(f"Unknown root resource: {root}")

    # Breadth-first discovery gives one deterministic shortest path per ID.
    parents = {root: None}
    pins = {}
    resources = {}
    pending = deque([root])
    edges = TopologicalSorter()
    unavailable = []

    def path(name):
        parts = []
        while name is not None:
            parts.append(name)
            name = parents[name]
        return " -> ".join(reversed(parts))

    while pending:
        name = pending.popleft()
        if name not in catalog:
            unavailable.append(f"Missing dependency: {path(name)} {pins[name]}")
            continue
        file, index = catalog[name]
        try:
            validate_package(index)
            unknown = sorted(set(index) - RESOURCE_FIELDS)
            if unknown:
                raise ValueError(f"Unknown resource fields: {', '.join(unknown)}")
        except ValueError as exc:
            raise ValueError(f"{path(name)} ({file}): {exc}") from exc
        version = index["version"]
        if name in pins and pins[name] != version:
            # Keep looking for a conflicting pin in another reachable branch.
            unavailable.append(f"Unavailable dependency: {path(name)} {pins[name]}, installed {version}")
            continue
        dependencies = dict(sorted(index.get("dependencies", {}).items()))
        resources[name] = {"id": name, "version": version,
                           "path": file.parent.name, "dependencies": dependencies}
        for target, pin in dependencies.items():
            if target == root:
                raise ValueError(f"Dependency cycle: {path(name)} -> {root}")
            edges.add(target, name)
            if target in pins and pins[target] != pin:
                raise ValueError(
                    f"Conflicting versions: {path(target)} {pins[target]} and {path(name)} -> {target} {pin}"
                )
            pins[target] = pin
            if target not in parents:
                parents[target] = name
                pending.append(target)

    if unavailable:
        raise ValueError(unavailable[0])
    try:
        edges.prepare()
    except CycleError as exc:
        cycle = exc.args[1]
        raise ValueError(f"Dependency cycle: {path(cycle[0])} -> {' -> '.join(cycle[1:])}") from exc

    validate_namespaces({name: catalog[name][1] for name in resources}, path)
    return {"root": root, "resources": [resources[name] for name in sorted(resources)]}


def validate_namespaces(manifests, path):
    namespaces = DuckDBNamespaces(path)
    for name, index in manifests.items():
        storage = index.get("storage", {})
        if not isinstance(storage, dict):
            raise ValueError(f"{path(name)}: invalid storage declaration")
        mounts = storage.get("restMounts", [])
        if not isinstance(mounts, list):
            raise ValueError(f"{path(name)}: invalid restMounts")
        if storage.get("driver") == "duckdb" and ("dataTypes" in index or mounts):
            namespaces.managed(name)
            for mount in mounts:
                if (not isinstance(mount, dict) or set(mount) != {"restConnection", "schema"}
                        or not isinstance(mount["schema"], str) or not isinstance(mount["restConnection"], str)):
                    raise ValueError(f"{path(name)}: invalid REST mount")
                namespaces.mount(name, mount["restConnection"], mount["schema"])

    # Check individual declarations after collisions, so e.g. FEED vs feed
    # retains both origins even when one spelling is invalid for deployment.
    for name, index in manifests.items():
        try:
            duckdb_storage(index)
            rest_declarations(index)
        except ValueError as exc:
            raise ValueError(f"{path(name)}: {exc}") from exc


class DuckDBNamespaces:
    """The compiler and the graph check share one case-insensitive namespace."""

    RESERVED = {"project", "main", "temp", "information_schema", "pg_catalog", "system"}

    def __init__(self, path=str):
        self.path = path
        self.claims = {}

    def managed(self, owner):
        self._claim("dp_" + owner, owner, "managed schema")

    def mount(self, owner, connection, schema):
        self._claim(schema, owner, f"REST mount {connection}")

    def _claim(self, schema, owner, origin):
        key = schema.lower()
        if key in self.RESERVED:
            raise ValueError(f"Reserved DuckDB schema {schema}: {self.path(owner)} ({origin})")
        if key in self.claims:
            other, previous = self.claims[key]
            raise ValueError(
                f"Conflicting DuckDB schema: {schema} claimed by {self.path(other)} ({previous}) "
                f"and {self.path(owner)} ({origin})"
            )
        self.claims[key] = (owner, origin)
