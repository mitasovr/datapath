"""Resolve a local package graph without loading assets or creating a project."""

from collections import deque
from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path

from .configured_catalog import unique
from .connections import NAME, duckdb_storage
from .resource_manifest import RESOURCE_FIELDS, validate_package
from .rest import rest_declarations
from .slots import ApplicationSlots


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
    resources = {}
    available = {}
    pending = deque([(root, None)])

    def path(name):
        parts = []
        while name is not None:
            parts.append(name)
            name = parents[name]
        return " -> ".join(reversed(parts))

    while pending:
        name, required = pending.popleft()
        file, index = catalog[name]
        try:
            validate_package(index)
            unknown = sorted(set(index) - RESOURCE_FIELDS)
            if unknown:
                raise ValueError(f"Unknown resource fields: {', '.join(unknown)}")
        except ValueError as exc:
            raise ValueError(f"{path(name)} ({file}): {exc}") from exc
        available[name] = index
        if required is not None and index["version"] != required:
            # Report the mismatch after checking for conflicting pins on other paths.
            continue
        dependencies = dict(sorted(index.get("dependencies", {}).items()))
        resources[name] = {"id": name, "version": index["version"],
                           "path": file.parent.name, "dependencies": dependencies}
        for target, pin in dependencies.items():
            if target == root:
                raise ValueError(f"Dependency cycle: {path(name)} -> {root}")
            if target not in parents and target in catalog:
                parents[target] = name
                pending.append((target, pin))

    validate_dependencies(resources, path, available=available)
    validate_namespaces(available, path)
    result = {"root": root, "resources": [resources[name] for name in sorted(resources)]}
    slots = ApplicationSlots(root, available)
    if slots.registry:
        result["slotRegistry"] = slots.registry
        if warnings := list(slots.warnings()):
            result["warnings"] = warnings
    return result


def validate_dependencies(resources, path=str, *, available=None):
    """Check all direct edges in the selected application, independent of binding order."""
    if available is None:
        available = resources
    pins = {}
    edges = TopologicalSorter()
    unavailable = []
    for name, resource in resources.items():
        for target, pin in sorted(resource.get("dependencies", {}).items()):
            edges.add(target, name)
            if target in pins:
                owner, previous = pins[target]
                if previous != pin:
                    raise ValueError(
                        f"Conflicting versions: {path(owner)} -> {target} {previous} "
                        f"and {path(name)} -> {target} {pin}"
                    )
                continue
            pins[target] = (name, pin)
            if target not in available:
                unavailable.append(f"Missing dependency: {path(name)} -> {target} {pin}")
            elif available[target]["version"] != pin:
                unavailable.append(
                    f"Unavailable dependency: {path(name)} -> {target} {pin}, "
                    f"installed {available[target]['version']}"
                )
    if unavailable:
        raise ValueError("\n".join(unavailable))
    try:
        edges.prepare()
    except CycleError as exc:
        cycle = exc.args[1]
        raise ValueError(f"Dependency cycle: {path(cycle[0])} -> {' -> '.join(cycle[1:])}") from exc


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


def application_packages(source, store):
    """Read only reachable manifests. The version directory can link to a local checkout."""
    if store is not None and not store.is_dir():
        raise ValueError(f"Expected a resource store directory: {store}")
    packages = {}
    pending = deque([(source.resolve(), None, None)])
    while pending:
        directory, expected, version = pending.popleft()
        if expected in packages:
            continue
        file = directory / "index.json"
        if file.is_symlink():
            raise ValueError(f"Resource manifest cannot be a symbolic link: {file}")
        if expected and not file.is_file():
            raise ValueError(f"Missing dependency: {expected} {version} in {store}")
        index = json.loads(file.read_text(), object_pairs_hook=unique)
        try:
            validate_package(index)
        except ValueError as exc:
            raise ValueError(f"{file}: {exc}") from exc
        key = index["id"]
        if expected and (key, index["version"]) != (expected, version):
            raise ValueError(f"Expected {expected} {version}, found {key} {index['version']}")
        if expected and "ui" in index and key in {"api", "assets", "graphql", "health", "runtime"}:
            raise ValueError(f"Reserved dependency path: {key}")
        packages[key] = (directory, index)
        for name, pin in sorted(index.get("dependencies", {}).items()):
            if store is None:
                raise ValueError(f"Missing dependency: {name} {pin}")
            pending.append(((store / name / pin).resolve(), name, pin))
    manifests = {key: data for key, (_, data) in packages.items()}
    validate_dependencies(manifests)
    validate_namespaces(manifests, str)
    order = TopologicalSorter()
    for name, index in manifests.items():
        edges = index.get("dependencies", {})
        order.add(name, *edges)
        for target in index.get("storage", {}).get("attachments", []):
            if target not in edges or manifests[target].get("storage", {}).get("driver") != "sqlite":
                raise ValueError(f"{name} must declare a direct SQLite dependency on {target}")
    return [packages[key] for key in order.static_order()]
