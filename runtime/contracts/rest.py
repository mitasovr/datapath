"""Static REST declarations. No credentials, permissions or network access."""
import hashlib
import json
import re

from .configured_catalog import load_yaml, unique
from .connections import NAME, declaration


def require(condition, message):
    if not condition:
        raise ValueError(f"Invalid REST {message}")


def named(value):
    return isinstance(value, str) and NAME.fullmatch(value)


def objects(value, kind):
    require(isinstance(value, dict) and value, kind)
    for name, item in value.items():
        require(named(name) and isinstance(item, dict), kind)
    return value


def rest_files(index):
    files = {}
    for name, entry in objects(index.get("restConnectors"), "connectors").items():
        path = entry.get("file")
        require(set(entry) == {"file"} and isinstance(path, str)
                and re.fullmatch(r"rest/[a-z][a-z0-9_]*\.(json|ya?ml)", path), "connector file")
        files[name] = path
    return files


def validate_spec(spec):
    require(isinstance(spec, dict) and not set(spec) - {
        "parameters", "auth", "check", "tables", "retries", "requests_per_second", "cache_ttl_seconds"
    }, "connector fields (the runtime owns the domain)")
    for key, low, high in (("cache_ttl_seconds", 0, 3600), ("retries", 0, 5),
                           ("requests_per_second", 1, 2**32-1)):
        if key in spec:
            require(type(spec[key]) is int and low <= spec[key] <= high, key)
    tables = objects(spec.get("tables"), "tables")
    check = spec.get("check")
    require(isinstance(check, dict) and set(check) == {"table", "operation"}
            and named(check["table"]) and check["table"] in tables and check["operation"] == "list",
            "check must select an existing table.list")
    params = spec.get("parameters", {})
    require(isinstance(params, dict), "parameters")
    if "auth" in spec:
        auth = spec["auth"]
        require(isinstance(auth, dict) and auth.get("type") in ("api_key", "bearer"), "authentication")
        key = auth.get("parameter")
        require(named(key) and key not in {"domain", "host", "url", "base_url", "origin", "port"}
                and set(params) == {key}, "credential parameter")
        field = params[key]
        require(isinstance(field, dict) and not set(field) - {"type", "label", "required"}
                and field.get("type") == "secret" and field.get("required") is True
                and isinstance(field.get("label", key), str), "secret definition")
        if auth["type"] == "api_key":
            header = auth.get("header")
            require(isinstance(header, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9-]*", header)
                    and header.lower() not in {"host", "accept", "connection", "transfer-encoding", "content-length",
                        "te", "upgrade", "trailer", "cookie", "forwarded", "expect", "origin", "referer",
                        "accept-encoding", "keep-alive", "user-agent"}
                    and not header.lower().startswith(("proxy-", "x-forwarded-")), "key header")
            require(set(auth) == {"type", "parameter", "header"}, "auth fields")
        else:
            require(set(auth) == {"type", "parameter"}, "auth fields")
    else:
        require(not params, "unused parameters")
    for table in tables.values():
        require(set(table) in ({"columns", "list"}, {"columns", "list", "get"}), "table fields")
        columns = table["columns"]
        require(isinstance(columns, dict) and columns and all(named(c) for c in columns), "columns")
        types = {}
        for name, kind in columns.items():
            if isinstance(kind, dict):
                require(set(kind) == {"type", "path"} and isinstance(kind["path"], str), "column mapping")
                kind = kind["type"]
            require(kind in ("VARCHAR", "BIGINT", "BOOLEAN", "DOUBLE"), "column type")
            types[name] = kind
        listing = table["list"]
        require(isinstance(listing, dict) and isinstance(listing.get("filters", {}), dict), "list")
        for column, filters in listing.get("filters", {}).items():
            kind = types.get(column)
            ops = {"eq"} if kind == "VARCHAR" else {"eq", "gt", "gte", "lt", "lte"}
            require(kind in ("VARCHAR", "BIGINT") and isinstance(filters, dict) and filters
                    and set(filters) <= ops and all(isinstance(v, str) and v for v in filters.values()),
                    "filter column or operator")
        for op in set(table) - {"columns"}:
            entry = table[op]
            allowed = {"filters", "pagination"} if op == "list" else {"not_found"}
            require(isinstance(entry, dict) and not set(entry) - allowed - {"path", "records"}, "operation")
            path = entry.get("path")
            require(isinstance(path, str) and path.startswith("/") and not path.startswith("//")
                    and not re.search(r"[\x00-\x20\\#]", path) and not re.search(r"(?i)%2[ef]|%5c", path)
                    and not {"..", "."}.intersection(path.split("?")[0].split("/")), "path")
            if op == "get":
                require(types.get("id") == "BIGINT" and path.count("{id}") == 1, "get path")
                path = path.replace("{id}", "1")
            require(not set("{}$").intersection(path), "address interpolation")


def rest_declarations(index):
    """Check mount references without opening connector files."""
    storage = index.get("storage", {})
    if not isinstance(storage, dict):
        require(not {"restConnectors", "restConnections"}.intersection(index), "storage")
        return {}, {}
    if not {"restConnectors", "restConnections"}.intersection(index) and "restMounts" not in storage:
        return {}, {}
    require(storage.get("driver") == "duckdb", "storage driver")
    files = rest_files(index)
    instances = objects(index.get("restConnections"), "connections")
    mounts = storage.get("restMounts")
    require(isinstance(mounts, list) and mounts, "mounts")
    result = {}
    schemas = {"main", "temp", "information_schema", "pg_catalog", "system"}
    for mount in mounts:
        require(isinstance(mount, dict) and set(mount) == {"restConnection", "schema"}, "mount")
        connection, schema = mount["restConnection"], mount["schema"]
        require(named(connection) and connection in instances and connection not in result, "mount reference")
        require(named(schema) and schema not in schemas and len(schema) <= 128, "mount schema")
        schemas.add(schema)
        instance = instances[connection]
        connector = instance.get("restConnector")
        require(named(connector) and connector in files and not set(instance) - {"restConnector", "prefill"},
                "connection reference or fields")
        prefill = instance.get("prefill", {})
        require(isinstance(prefill, dict) and not set(prefill) - {"domain"}
                and isinstance(prefill.get("domain", ""), str), "prefill")
        result[connection] = {"schema": schema, "connector": connector, "prefill": prefill}
    require(result.keys() == instances.keys(), "unmounted connection")
    return files, result


def rest_bindings(root, index, checked=None):
    files, result = rest_declarations(index)
    specs = {}
    for name, path in files.items():
        text = declaration(root, path, checked)
        spec = json.loads(text, object_pairs_hook=unique) if path.endswith(".json") else load_yaml(text)
        validate_spec(spec)
        specs[name] = spec
    for connection, mount in result.items():
        connector, schema = mount["connector"], mount["schema"]
        # A suggested domain must never change previously confirmed settings.
        payload = [index.get("id"), connection, connector, schema, specs[connector]]
        revision = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        mount.update(spec=specs[connector], revision=revision)
    return result
