#!/usr/bin/env python3
"""Compile project resources into one deterministic runtime input tree."""

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path
import sys
from urllib.parse import urlsplit
from frontend_snapshot import write_frontend_snapshot


RUNTIME = Path(__file__).resolve().parents[2]
if str(RUNTIME) not in sys.path:
    sys.path.insert(0, str(RUNTIME))

from contracts.action_context import validate_interface_action_context


IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")
ROUTE_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
ROUTE_PATH = re.compile(
    r"^(?!(?:.*/)?\.{1,2}(?:/|$))(?:[A-Za-z0-9._-]+|:[A-Za-z][A-Za-z0-9_]*)(?:/(?:[A-Za-z0-9._-]+|:[A-Za-z][A-Za-z0-9_]*))*$"
)
SAFE_RELATIVE_PATH = re.compile(r"^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$")
RESOURCE_PREFIX = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._~-]*(?:/[A-Za-z0-9][A-Za-z0-9._~-]*)*$"
)
RESERVED_RESOURCE_PREFIXES = {"api", "graphql", "runtime"}
CACHE_VERSION = 9


def read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Cannot read JSON file {path}: {error}") from error


def resolve_inside(root: Path, relative: str) -> Path:
    resolved = (root / relative).resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError(f"Path escapes resource directory: {relative}")
    if not resolved.is_file():
        raise ValueError(f"Resource file does not exist: {resolved}")
    return resolved


def require_identifier(value: str, label: str):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError(f"{label} must match {IDENTIFIER.pattern}: {value!r}")


def require_route_identifier(value: str, label: str):
    if not isinstance(value, str) or not ROUTE_IDENTIFIER.fullmatch(value):
        raise ValueError(f"{label} must match {ROUTE_IDENTIFIER.pattern}: {value!r}")


def find_entry(entries, entry_id, kind, resource_id):
    for entry in entries:
        if entry.get("id") == entry_id and isinstance(entry.get("file"), str):
            return entry
    raise ValueError(f"Resource {resource_id} references unknown {kind}: {entry_id}")


def validate_route_tree(routes, interface_ids, resource_id):
    if not isinstance(routes, dict) or set(routes) != {"version", "root"}:
        raise ValueError(f"Resource {resource_id} routing must contain version and root")
    if routes.get("version") != 1 or not isinstance(routes.get("root"), dict):
        raise ValueError(f"Resource {resource_id} routing must use version 1 and an object root")

    route_ids = set()

    def search_scalar_accepts(declaration, value):
        kind = declaration.get("type") if isinstance(declaration, dict) else None
        if kind == "string":
            return isinstance(value, str) and (value != "" or declaration.get("allowEmpty") is not False)
        if kind == "enum":
            return isinstance(value, str) and value in declaration.get("values", [])
        if kind == "boolean":
            return isinstance(value, bool)
        if kind not in {"integer", "number"} or isinstance(value, bool):
            return False
        if not isinstance(value, (int, float)) or (kind == "integer" and not isinstance(value, int)):
            return False
        return (
            (declaration.get("minimum") is None or value >= declaration["minimum"])
            and (declaration.get("maximum") is None or value <= declaration["maximum"])
        )

    def validate_search_parameter(name, declaration, *, allow_default=True):
        if not isinstance(declaration, dict):
            raise ValueError(
                f"Resource {resource_id} search parameter {name} must be an object"
            )
        kind = declaration.get("type")
        allowed = {
            "string": {"type", "allowEmpty", "default"},
            "enum": {"type", "values", "default"},
            "integer": {"type", "minimum", "maximum", "default"},
            "number": {"type", "minimum", "maximum", "default"},
            "boolean": {"type", "default"},
        }.get(kind)
        if allowed is None:
            raise ValueError(
                f"Resource {resource_id} search parameter {name} has unsupported type {kind!r}"
            )
        if not allow_default:
            allowed -= {"default"}
        unknown = set(declaration) - allowed
        if unknown:
            raise ValueError(
                f"Resource {resource_id} search parameter {name} has unknown fields: "
                f"{', '.join(sorted(unknown))}"
            )
        default = declaration.get("default")
        if kind == "string":
            if "allowEmpty" in declaration and not isinstance(declaration["allowEmpty"], bool):
                raise ValueError(f"Resource {resource_id} search parameter {name} allowEmpty must be boolean")
            if default is not None and not isinstance(default, str):
                raise ValueError(f"Resource {resource_id} search parameter {name} default must be a string")
            if default == "" and declaration.get("allowEmpty") is False:
                raise ValueError(f"Resource {resource_id} search parameter {name} default cannot be empty")
        elif kind == "enum":
            values = declaration.get("values")
            if not isinstance(values, list) or not values or not all(isinstance(item, str) for item in values):
                raise ValueError(f"Resource {resource_id} search parameter {name} values must be strings")
            if len(set(values)) != len(values):
                raise ValueError(f"Resource {resource_id} search parameter {name} values must be unique")
            if default is not None and default not in values:
                raise ValueError(f"Resource {resource_id} search parameter {name} default must be one of values")
        elif kind in {"integer", "number"}:
            numeric = lambda item: isinstance(item, (int, float)) and not isinstance(item, bool)
            minimum = declaration.get("minimum")
            maximum = declaration.get("maximum")
            if any(value is not None and not numeric(value) for value in (minimum, maximum)):
                raise ValueError(f"Resource {resource_id} search parameter {name} bounds must be numeric")
            if default is not None and (
                not numeric(default) or (kind == "integer" and not isinstance(default, int))
            ):
                raise ValueError(f"Resource {resource_id} search parameter {name} has an invalid default")
            if minimum is not None and maximum is not None and minimum > maximum:
                raise ValueError(f"Resource {resource_id} search parameter {name} minimum exceeds maximum")
            if default is not None and (
                (minimum is not None and default < minimum)
                or (maximum is not None and default > maximum)
            ):
                raise ValueError(f"Resource {resource_id} search parameter {name} default is outside its range")
        elif kind == "boolean" and default is not None and not isinstance(default, bool):
            raise ValueError(f"Resource {resource_id} search parameter {name} default must be boolean")

    def validate_search(search, route_id, inherited):
        effective = set(inherited)
        if search is None:
            return effective
        if not isinstance(search, dict):
            raise ValueError(f"Resource {resource_id} route {route_id} search must be an object")
        for name, declaration in search.items():
            if not isinstance(name, str) or not ROUTE_IDENTIFIER.fullmatch(name):
                raise ValueError(f"Resource {resource_id} has invalid search parameter {name!r}")
            if name in effective:
                raise ValueError(
                    f"Resource {resource_id} route {route_id} redeclares search parameter {name}"
                )
            effective.add(name)
            if isinstance(declaration, dict) and declaration.get("type") == "array":
                unknown = set(declaration) - {"type", "items", "default"}
                if unknown:
                    raise ValueError(
                        f"Resource {resource_id} search parameter {name} has unknown fields: "
                        f"{', '.join(sorted(unknown))}"
                    )
                validate_search_parameter(name, declaration.get("items"), allow_default=False)
                if "default" in declaration:
                    if not isinstance(declaration["default"], list):
                        raise ValueError(f"Resource {resource_id} search parameter {name} default must be an array")
                    if any(
                        not search_scalar_accepts(declaration.get("items"), item)
                        for item in declaration["default"]
                    ):
                        raise ValueError(
                            f"Resource {resource_id} search parameter {name} array default contains an invalid item"
                        )
            else:
                validate_search_parameter(name, declaration)
        return effective

    def visit(node, inherited_search=None):
        inherited_search = inherited_search or set()
        if not isinstance(node, dict):
            raise ValueError(f"Resource {resource_id} route node must be an object")
        unknown = set(node) - {"id", "path", "index", "interface", "search", "children"}
        if unknown:
            raise ValueError(
                f"Resource {resource_id} route has unknown fields: {', '.join(sorted(unknown))}"
            )
        route_id = node.get("id")
        if not isinstance(route_id, str) or not ROUTE_IDENTIFIER.fullmatch(route_id):
            raise ValueError(f"Resource {resource_id} has an invalid route id: {route_id!r}")
        if route_id in route_ids:
            raise ValueError(f"Resource {resource_id} has duplicate route id: {route_id}")
        route_ids.add(route_id)
        effective_search = validate_search(node.get("search"), route_id, inherited_search)

        path = node.get("path")
        if path is not None and (not isinstance(path, str) or not ROUTE_PATH.fullmatch(path)):
            raise ValueError(f"Resource {resource_id} route {route_id} has an invalid relative path")
        index = node.get("index")
        if index is not None and index is not True:
            raise ValueError(f"Resource {resource_id} route {route_id} index must be true")
        children = node.get("children", [])
        if not isinstance(children, list):
            raise ValueError(f"Resource {resource_id} route {route_id} children must be an array")
        if index and (path is not None or "children" in node):
            raise ValueError(f"Resource {resource_id} index route {route_id} cannot have path or children")

        interface_id = node.get("interface")
        if interface_id is not None and interface_id not in interface_ids:
            raise ValueError(
                f"Resource {resource_id} route {route_id} references unknown interface {interface_id}"
            )
        dynamic_parameters = [
            segment for segment in (path or "").split("/") if segment.startswith(":")
        ]
        if len(set(dynamic_parameters)) != len(dynamic_parameters):
            raise ValueError(
                f"Resource {resource_id} route {route_id} repeats a dynamic parameter"
            )

        if sum(child.get("index") is True for child in children if isinstance(child, dict)) > 1:
            raise ValueError(f"Resource {resource_id} route {route_id} has multiple index routes")
        sibling_paths = {}
        for child in children:
            if isinstance(child, dict) and isinstance(child.get("path"), str):
                normalized = "/".join(
                    ":" if segment.startswith(":") else segment
                    for segment in child["path"].split("/")
                )
                if normalized in sibling_paths:
                    raise ValueError(
                        f"Resource {resource_id} routes {sibling_paths[normalized]} and "
                        f"{child.get('id')} have a colliding sibling path"
                    )
                sibling_paths[normalized] = child.get("id")
            visit(child, effective_search)

    visit(routes["root"])
    return routes


def compile_frontend_resource(resource_directory: Path, index):
    resource_id = index["id"]
    interfaces = index.get("interfaces", [])
    queries = index.get("queries", [])
    entrypoint = index.get("entrypoint", {})
    interface_entry = find_entry(
        interfaces, entrypoint.get("interface"), "interface", resource_id
    )
    compiled_interfaces = {}
    for entry in interfaces:
        interface_id = entry.get("id")
        require_identifier(interface_id, "Interface id")
        if interface_id in compiled_interfaces:
            raise ValueError(f"Duplicate interface id in resource {resource_id}: {interface_id}")
        interface_path = resolve_inside(resource_directory, entry["file"])
        compiled_interface = read_json(interface_path)
        for element in compiled_interface["elements"].values():
            if element["type"] in {"Vega", "VegaLite", "TaskTracker"}:
                props = element["props"]
                reference = props.get("spec", {}).get("$file")
                if not isinstance(reference, str) or not reference or Path(reference).is_absolute():
                    raise ValueError(f"{element['type']} requires a relative spec.$file")
                relative = interface_path.parent.relative_to(resource_directory) / reference
                props["spec"] = read_json(resolve_inside(resource_directory, relative))
        issues = validate_interface_action_context(compiled_interface)
        if issues:
            raise ValueError(issues[0].message)
        compiled_interfaces[interface_id] = compiled_interface

    compiled_routes = None
    routing = index.get("routing")
    if routing is not None:
        if not isinstance(routing, dict) or set(routing) != {"file"}:
            raise ValueError(f"Resource {resource_id} routing must contain only file")
        routing_file = routing.get("file")
        if not isinstance(routing_file, str):
            raise ValueError(f"Resource {resource_id} routing.file must be a string")
        compiled_routes = validate_route_tree(
            read_json(resolve_inside(resource_directory, routing_file)),
            set(compiled_interfaces),
            resource_id,
        )
    compiled_queries = {}
    for entry in queries:
        query_id = entry.get("id")
        require_identifier(query_id, "Query id")
        compiled_queries[query_id] = {
            "id": query_id,
            "document": resolve_inside(resource_directory, entry["file"]).read_text(),
        }
        if "smokeVariables" in entry:
            if not isinstance(entry["smokeVariables"], dict):
                raise ValueError(
                    f"Query {query_id} smokeVariables must be an object"
                )
            compiled_queries[query_id]["smokeVariables"] = entry["smokeVariables"]

    compiled = {
        "id": resource_id,
        "interface": compiled_interfaces[interface_entry["id"]],
        "interfaces": compiled_interfaces,
        "queries": compiled_queries,
    }
    if compiled_routes is not None:
        compiled["routes"] = compiled_routes
    return compiled


def compile_resource(resource_directory: Path, resource_path: str, project_id: str):
    index = read_json(resource_directory / "index.json")
    allowed = {
        "version", "id", "entrypoint", "interfaces", "queries", "routing",
        "schemas", "storage", "dataTypes", "extractionFormats", "sourceFormats", "stableContracts", "contractAssertions", "contractMappings", "steampipe",
        "sql", "hasura",
    }
    unsupported = sorted(set(index) - allowed)
    if unsupported:
        raise ValueError(
            f"Resource manifest has unsupported fields: {', '.join(unsupported)}"
        )
    resource_id = index.get("id")
    require_identifier(resource_id, "Resource id")
    contribution = {
        "resource": {"id": resource_id, "path": resource_path, "projectId": project_id},
        "frontend": None,
        "plugins": [],
        "connections": [],
        "schemas": [],
        "dataTypes": [],
        "extractionFormats": [],
        "sourceFormats": [],
        "stableContracts": [],
        "contractAssertions": [],
        "contractMappings": [],
        "sql": [],
        "subgraph": None,
    }
    if index.get("interfaces"):
        contribution["frontend"] = compile_frontend_resource(resource_directory, index)

    for entry in index.get("schemas", []):
        schema_id = entry.get("id")
        require_identifier(schema_id, "Schema id")
        contribution["schemas"].append({
            "id": schema_id,
            "schema": read_json(resolve_inside(resource_directory, entry["file"])),
        })

    seen_extraction_formats = set()
    for entry in index.get("extractionFormats", []):
        if (
            not isinstance(entry, dict)
            or not {"id", "file", "schema"}.issubset(entry)
            or set(entry) - {"id", "file", "schema", "metadata", "fixtures"}
        ):
            raise ValueError(
                f"Resource {resource_id} extraction formats require id, file, and schema with optional metadata and fixtures"
            )
        declaration_id = entry["id"]
        require_identifier(declaration_id, "Extraction format id")
        if declaration_id in seen_extraction_formats:
            raise ValueError(
                f"Resource {resource_id} has duplicate extraction format {declaration_id}"
            )
        seen_extraction_formats.add(declaration_id)
        format_source = resolve_inside(resource_directory, entry["file"]).read_text()
        output_schema = read_json(resolve_inside(resource_directory, entry["schema"]))
        metadata = (
            read_json(resolve_inside(resource_directory, entry["metadata"]))
            if "metadata" in entry
            else None
        )
        if metadata is not None and not isinstance(metadata, dict):
            raise ValueError(
                f"Resource {resource_id} extraction format {declaration_id} metadata must be an object"
            )
        fixtures = []
        fixture_ids = set()
        for fixture in entry.get("fixtures", []):
            if not isinstance(fixture, dict) or set(fixture) != {"id", "input", "expected"}:
                raise ValueError(
                    f"Resource {resource_id} extraction format {declaration_id} has an invalid fixture"
                )
            fixture_id = fixture["id"]
            require_identifier(fixture_id, "Extraction fixture id")
            if fixture_id in fixture_ids:
                raise ValueError(
                    f"Resource {resource_id} extraction format {declaration_id} has duplicate fixture {fixture_id}"
                )
            fixture_ids.add(fixture_id)
            fixtures.append({
                "id": fixture_id,
                "input": read_json(resolve_inside(resource_directory, fixture["input"])),
                "expected": read_json(resolve_inside(resource_directory, fixture["expected"])),
            })
        canonical_schema = json.dumps(
            output_schema, sort_keys=True, separators=(",", ":")
        )
        canonical_metadata = json.dumps(
            metadata, sort_keys=True, separators=(",", ":")
        )
        canonical_fixtures = json.dumps(
            fixtures, sort_keys=True, separators=(",", ":")
        )
        digest = hashlib.sha256(
            (
                format_source + "\0" + canonical_schema + "\0"
                + canonical_metadata + "\0" + canonical_fixtures
            ).encode()
        ).hexdigest()
        contribution["extractionFormats"].append({
            "resourceId": resource_id,
            "id": declaration_id,
            "format": format_source,
            "outputSchema": output_schema,
            "digest": digest,
            **({"metadata": metadata} if metadata is not None else {}),
            **({"fixtures": fixtures} if fixtures else {}),
        })

    seen_source_formats = set()
    for entry in index.get("sourceFormats", []):
        if not isinstance(entry, dict) or set(entry) != {"id", "file"}:
            raise ValueError(f"Resource {resource_id} source formats require id and file")
        declaration_id = entry["id"]
        require_identifier(declaration_id, "Source format id")
        if declaration_id in seen_source_formats:
            raise ValueError(f"Resource {resource_id} has duplicate source format {declaration_id}")
        seen_source_formats.add(declaration_id)
        declaration = read_json(resolve_inside(resource_directory, entry["file"]))
        if not isinstance(declaration, dict):
            raise ValueError(f"Resource {resource_id} source format must be an object")
        contribution["sourceFormats"].append(declaration)

    seen_stable_contracts = set()
    for entry in index.get("stableContracts", []):
        if not isinstance(entry, dict) or set(entry) != {"id", "version", "schema"}:
            raise ValueError(
                f"Resource {resource_id} stable contracts require id, version, and schema"
            )
        identity = (entry["id"], entry["version"])
        require_identifier(entry["id"], "Stable contract id")
        if not entry["version"] or identity in seen_stable_contracts:
            raise ValueError(f"Resource {resource_id} has invalid stable contract {identity}")
        seen_stable_contracts.add(identity)
        contribution["stableContracts"].append({
            "id": entry["id"],
            "version": entry["version"],
            "schema": read_json(resolve_inside(resource_directory, entry["schema"])),
        })

    seen_assertion_sets = set()
    for entry in index.get("contractAssertions", []):
        if not isinstance(entry, dict) or set(entry) != {"id", "file"}:
            raise ValueError(
                f"Resource {resource_id} contract assertions require id and file"
            )
        assertion_id = entry["id"]
        require_identifier(assertion_id, "Contract assertion id")
        if assertion_id in seen_assertion_sets:
            raise ValueError(
                f"Resource {resource_id} has duplicate contract assertion set {assertion_id}"
            )
        seen_assertion_sets.add(assertion_id)
        contribution["contractAssertions"].append({
            "resourceId": resource_id,
            "id": assertion_id,
            "declaration": read_json(resolve_inside(resource_directory, entry["file"])),
        })

    seen_contract_mappings = set()
    for entry in index.get("contractMappings", []):
        if not isinstance(entry, dict) or set(entry) != {"id", "file"}:
            raise ValueError(
                f"Resource {resource_id} contract mappings require id and file"
            )
        mapping_id = entry["id"]
        require_identifier(mapping_id, "Contract mapping id")
        if mapping_id in seen_contract_mappings:
            raise ValueError(
                f"Resource {resource_id} has duplicate contract mapping {mapping_id}"
            )
        seen_contract_mappings.add(mapping_id)
        declaration = read_json(resolve_inside(resource_directory, entry["file"]))
        required = {
            "id", "version", "status", "sourceFormat", "targetContract", "view",
            "confidence", "fields", "assumptions", "diagnostics",
        }
        if (
            not isinstance(declaration, dict)
            or not required <= set(declaration) <= required | {"reconciliationAnchor"}
            or declaration.get("reconciliationAnchor", "transaction_type") != "transaction_type"
        ):
            raise ValueError(
                f"Resource {resource_id} contract mapping {mapping_id} has invalid fields"
            )
        if declaration["id"] != mapping_id or not declaration["version"]:
            raise ValueError(
                f"Resource {resource_id} contract mapping {mapping_id} has invalid identity"
            )
        if declaration["status"] not in {"proposal", "needs_confirmation", "active"}:
            raise ValueError(
                f"Resource {resource_id} contract mapping {mapping_id} has invalid status"
            )
        for key in ("sourceFormat", "targetContract"):
            identity = declaration[key]
            if (
                not isinstance(identity, dict)
                or set(identity) != {"id", "version"}
                or not isinstance(identity["id"], str)
                or not identity["id"]
                or not isinstance(identity["version"], str)
                or not identity["version"]
            ):
                raise ValueError(
                    f"Resource {resource_id} contract mapping {mapping_id} has invalid {key}"
                )
        require_identifier(declaration["view"], "Contract mapping view")
        confidence = declaration["confidence"]
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or confidence < 0
            or confidence > 1
        ):
            raise ValueError(
                f"Resource {resource_id} contract mapping {mapping_id} has invalid confidence"
            )
        fields = declaration["fields"]
        if not isinstance(fields, list) or not fields:
            raise ValueError(
                f"Resource {resource_id} contract mapping {mapping_id} requires fields"
            )
        targets = set()
        for field in fields:
            if (
                not isinstance(field, dict)
                or set(field) != {"target", "sources", "expression", "conversion"}
                or not isinstance(field["target"], str)
                or not field["target"]
                or field["target"] in targets
                or not isinstance(field["sources"], list)
                or not all(isinstance(source, str) and source for source in field["sources"])
                or not isinstance(field["expression"], str)
                or not field["expression"]
                or not isinstance(field["conversion"], str)
                or not field["conversion"]
            ):
                raise ValueError(
                    f"Resource {resource_id} contract mapping {mapping_id} has invalid field mapping"
                )
            targets.add(field["target"])
        if not isinstance(declaration["assumptions"], list) or not all(
            isinstance(value, str) and value for value in declaration["assumptions"]
        ):
            raise ValueError(
                f"Resource {resource_id} contract mapping {mapping_id} has invalid assumptions"
            )
        if not isinstance(declaration["diagnostics"], list):
            raise ValueError(
                f"Resource {resource_id} contract mapping {mapping_id} has invalid diagnostics"
            )
        contribution["contractMappings"].append({
            "resourceId": resource_id,
            **declaration,
        })

    storage = index.get("storage")
    compiled_storage = None
    if "storage" in index:
        if not isinstance(storage, dict) or set(storage) != {"driver", "path"}:
            raise ValueError(f"Resource {resource_id} storage must declare only driver and path")
        if storage["driver"] != "sqlite":
            raise ValueError(f"Resource {resource_id} storage driver must be sqlite")
        storage_path = storage["path"]
        if (
            not isinstance(storage_path, str)
            or not SAFE_RELATIVE_PATH.fullmatch(storage_path)
            or any(part in ("", ".", "..") for part in storage_path.split("/"))
        ):
            raise ValueError(f"Resource {resource_id} has an invalid storage path")
        resolve_inside(resource_directory, "dbt/dbt_project.yml")
        compiled_storage = {"driver": "sqlite", "path": storage_path}

    declarations = index.get("dataTypes", [])
    if not isinstance(declarations, list):
        raise ValueError(f"Resource {resource_id} dataTypes must be an array")
    for declaration in declarations:
        if not isinstance(declaration, dict) or set(declaration) - {
            "type", "table", "schema", "writeCheck", "sourceInstance"
        }:
            raise ValueError(f"Resource {resource_id} has an invalid inline data type declaration")
        data_type = declaration.get("type")
        require_identifier(data_type, "Data type")
        table = declaration.get("table")
        require_identifier(table, "Data type table")
        schema_reference = declaration.get("schema")
        if not isinstance(schema_reference, str) or not schema_reference:
            raise ValueError(f"Data type {data_type} requires schema")
        if compiled_storage is None:
            raise ValueError(f"Resource {resource_id} requires storage for data types")
        schema = read_json(resolve_inside(resource_directory, schema_reference))
        if not isinstance(schema, dict):
            raise ValueError(f"Data type {data_type} schema must be an object")
        compiled_data_type = {
            "type": data_type,
            "table": table,
            "resourceId": resource_id,
            "storage": compiled_storage,
            "schema": schema,
        }
        if "writeCheck" in declaration:
            check = declaration["writeCheck"]
            require_identifier(check, f"Data type {data_type} writeCheck")
            compiled_data_type["writeCheck"] = check
        if "sourceInstance" in declaration:
            binding = declaration["sourceInstance"]
            if not isinstance(binding, dict) or set(binding) != {
                "type", "idField", "snapshotFields"
            }:
                raise ValueError(f"Data type {data_type} has an invalid sourceInstance binding")
            require_identifier(binding.get("type"), "Source instance data type")
            require_identifier(binding.get("idField"), "Source instance id field")
            snapshot_fields = binding.get("snapshotFields")
            if not isinstance(snapshot_fields, dict) or not snapshot_fields:
                raise ValueError(f"Data type {data_type} requires sourceInstance snapshotFields")
            for target, source in snapshot_fields.items():
                require_identifier(target, "Source instance snapshot target")
                require_identifier(source, "Source instance snapshot source")
            compiled_data_type["sourceInstance"] = binding
        contribution["dataTypes"].append(compiled_data_type)

    steampipe_path = index.get("steampipe")
    if steampipe_path:
        declaration = read_json(resolve_inside(resource_directory, steampipe_path))
        if declaration.get("version") != 1 or not isinstance(declaration.get("plugins"), list):
            raise ValueError(f"Invalid Steampipe declaration in resource {resource_id}")
        for plugin in declaration["plugins"]:
            plugin_id = plugin.get("id")
            require_identifier(plugin_id, "Steampipe plugin id")
            source = plugin.get("source")
            version = plugin.get("version")
            if not isinstance(source, str) or not isinstance(version, str):
                raise ValueError(f"Plugin {plugin_id} requires source and version")
            contribution["plugins"].append(
                {"id": plugin_id, "source": source, "version": version}
            )
            for connection in plugin.get("connections", []):
                name = connection.get("name")
                require_identifier(name, "Steampipe connection name")
                contribution["connections"].append({
                    "name": name,
                    "plugin": f"{plugin_id}@{version}",
                    "config": connection.get("config", {}),
                })

    for relative_sql in index.get("sql", []):
        sql_path = resolve_inside(resource_directory, relative_sql)
        contribution["sql"].append({"source": sql_path.name, "content": sql_path.read_text()})

    hasura_path = index.get("hasura")
    if hasura_path:
        subgraph = read_json(resolve_inside(resource_directory, hasura_path))
        name = subgraph.get("name")
        require_identifier(name, "Hasura subgraph name")
        if not isinstance(subgraph.get("objects"), list):
            raise ValueError(f"Hasura subgraph {name} must contain an objects array")
        contribution["subgraph"] = subgraph
    if compiled_storage is not None:
        contribution["sqliteCollections"] = {
            "resourceId": resource_id,
            "storage": compiled_storage,
            "collections": sqlite_collections(resource_id, contribution["subgraph"]),
        }
    return contribution


def sqlite_collections(resource_id, subgraph):
    collections = {}
    for item in subgraph["objects"] if subgraph else []:
        if item.get("kind") != "DataConnectorLink":
            continue
        definition = item["definition"]
        url = definition.get("url", {}).get("singleUrl", {}).get("value")
        if not isinstance(url, str):
            continue
        endpoint = urlsplit(url)
        if endpoint.hostname != "sqlite-connector" or endpoint.path != f"/ndc/{resource_id}":
            continue
        schema = definition["schema"]["schema"]
        for collection in schema["collections"]:
            name = collection["name"]
            require_identifier(name, "SQLite collection name")
            fields = schema["object_types"][collection["type"]]["fields"]
            array_columns = {}
            for field, column in fields.items():
                column_type = column["type"]
                if column_type["type"] == "nullable":
                    column_type = column_type["underlying_type"]
                if column_type["type"] != "array":
                    continue
                require_identifier(field, "SQLite JSON array column")
                element = column_type["element_type"]
                if element["type"] != "named" or element["name"] not in ("text", "json"):
                    raise ValueError(f"SQLite collection {name}.{field} requires a text or json array")
                array_columns[field] = element["name"]
            entry = {"name": name}
            if array_columns:
                entry["jsonArrayColumns"] = array_columns
            if name in collections and collections[name] != entry:
                raise ValueError(f"Conflicting declarations for SQLite collection {resource_id}.{name}")
            collections[name] = entry
    return [collections[name] for name in sorted(collections)]


def validate_composition(subgraphs):
    """Reject names that would collide in the composed GraphQL schema."""
    root_fields = {}
    type_names = {}
    for subgraph in subgraphs.values():
        scope = subgraph.get("graphql", {}).get("scope")
        if not isinstance(scope, str) or not re.fullmatch(r"[A-Za-z][_0-9A-Za-z]*", scope):
            raise ValueError(f"Subgraph {subgraph['name']} must declare a valid graphql.scope")
        root_prefix = f"{subgraph['name']}__{scope}__"
        pascal = lambda value: "".join(
            word[:1].upper() + word[1:]
            for word in re.split(r"[^A-Za-z0-9]+", value) if word
        )
        type_prefix = f"{pascal(subgraph['name'])}__{pascal(scope)}__"
        for item in subgraph["objects"]:
            graphql = item.get("definition", {}).get("graphql", {})
            for key in ("queryRootField", "subscriptionRootField"):
                value = graphql.get("selectMany", {}).get(key) or graphql.get(key)
                if isinstance(value, str):
                    projected = root_prefix + value
                    if projected in root_fields:
                        raise ValueError(f"Conflicting composed GraphQL root field: {projected}")
                    root_fields[projected] = subgraph["name"]
            for key in ("typeName", "orderByExpressionType"):
                value = graphql.get(key)
                if isinstance(value, str):
                    projected = type_prefix + value
                    if projected in type_names:
                        raise ValueError(f"Conflicting composed GraphQL type: {projected}")
                    type_names[projected] = subgraph["name"]


def emit_compiled(
    contributions,
    output_directory: Path,
    cache_entries=None,
    frontend_project=None,
):
    plugins = {}
    connections = {}
    subgraphs = {}
    resource_index = []
    frontend_resources = []
    sql_entries = []
    schemas = {}
    data_types = {}
    sqlite_registry = {}
    extraction_formats = []
    source_formats = []
    stable_contracts = []
    contract_assertions = []
    contract_mappings = []
    resource_ids = set()
    for contribution in contributions:
        resource = contribution["resource"]
        resource_id = resource["id"]
        if resource_id in resource_ids:
            raise ValueError(f"Duplicate resource id across projects: {resource_id}")
        resource_ids.add(resource_id)
        resource_index.append(resource)
        if contribution["frontend"]:
            frontend_resources.append(contribution["frontend"])
        for schema in contribution.get("schemas", []):
            schema_id = schema["id"]
            if schema_id in schemas:
                raise ValueError(f"Duplicate JSON Schema id: {schema_id}")
            schemas[schema_id] = schema["schema"]
        for data_type in contribution.get("dataTypes", []):
            name = data_type["type"]
            if name in data_types:
                raise ValueError(f"Duplicate data type: {name}")
            data_types[name] = data_type
        if "sqliteCollections" in contribution:
            sqlite_registry[resource_id] = contribution["sqliteCollections"]
        extraction_formats.extend(contribution.get("extractionFormats", []))
        source_formats.extend(contribution.get("sourceFormats", []))
        stable_contracts.extend(contribution.get("stableContracts", []))
        contract_assertions.extend(contribution.get("contractAssertions", []))
        contract_mappings.extend(contribution.get("contractMappings", []))
        for plugin in contribution["plugins"]:
            plugin_id = plugin["id"]
            if plugin_id in plugins and plugins[plugin_id] != plugin:
                raise ValueError(f"Conflicting declarations for Steampipe plugin {plugin_id}")
            plugins[plugin_id] = plugin
        for connection in contribution["connections"]:
            name = connection["name"]
            if name in connections and connections[name] != connection:
                raise ValueError(f"Conflicting Steampipe connection {name}")
            connections[name] = connection
        sql_entries.extend((resource_id, item) for item in contribution["sql"])
        subgraph = contribution["subgraph"]
        if subgraph:
            name = subgraph["name"]
            if name in subgraphs:
                raise ValueError(f"Duplicate Hasura subgraph name: {name}")
            subgraphs[name] = subgraph

    if not subgraphs:
        raise ValueError("The project does not declare any Hasura subgraphs")
    validate_composition(subgraphs)
    sorted_frontend = sorted(frontend_resources, key=lambda item: item["id"])
    if output_directory.exists():
        shutil.rmtree(output_directory)
    steampipe_output = output_directory / "steampipe"
    hasura_output = output_directory / "hasura"
    frontend_output = output_directory / "frontend"
    form_api_output = output_directory / "form-api"
    processing_output = output_directory / "processing"
    steampipe_output.mkdir(parents=True)
    hasura_output.mkdir(parents=True)
    (frontend_output / "resources").mkdir(parents=True)
    form_api_output.mkdir(parents=True)
    processing_output.mkdir(parents=True)

    install_specs = [
        f"{plugin['source'].rsplit('/', 1)[-1]}@{plugin['version']}"
        for plugin in sorted(plugins.values(), key=lambda item: item["id"])
    ]
    (steampipe_output / "plugins.txt").write_text("\n".join(install_specs) + "\n")
    (steampipe_output / "connections.json").write_text(
        json.dumps(sorted(connections.values(), key=lambda item: item["name"]), indent=2) + "\n"
    )
    (steampipe_output / "ready-schemas.txt").write_text("\n".join(sorted(connections)) + "\n")
    with (steampipe_output / "bootstrap.sql").open("w") as target:
        target.write("set client_min_messages = warning;\n")
        for resource_id, sql in sql_entries:
            target.write(f"\n-- Resource: {resource_id}; source: {sql['source']}\n")
            target.write(sql["content"].rstrip() + "\n")
    (hasura_output / "subgraphs.json").write_text(
        json.dumps([subgraphs[name] for name in sorted(subgraphs)], indent=2) + "\n"
    )
    for resource in sorted_frontend:
        (frontend_output / "resources" / f"{resource['id']}.json").write_text(
            json.dumps(resource, indent=2) + "\n"
        )
    default_resource = (
        frontend_project["defaultResource"]
        if frontend_project is not None
        else (sorted_frontend[0]["id"] if sorted_frontend else None)
    )
    resource_prefixes = (
        frontend_project["prefixes"] if frontend_project is not None else {}
    )
    (frontend_output / "index.json").write_text(json.dumps({
        "defaultResource": default_resource,
        "graphqlResources": {
            f"{subgraph['name']}__{subgraph['graphql']['scope']}__": {"id": contribution["resource"]["id"], "scope": subgraph["graphql"]["scope"]}
            for contribution in contributions if (subgraph := contribution["subgraph"])
        },
        "resources": [
            {
                "id": resource["id"],
                "label": resource["id"],
                "file": f"resources/{resource['id']}.json",
                **({
                    "prefix": resource_prefixes[resource["id"]],
                    "isDefault": resource["id"] == default_resource,
                } if frontend_project is not None else {}),
            }
            for resource in sorted_frontend
        ],
    }, indent=2) + "\n")
    if frontend_project is not None:
        default_prefix = resource_prefixes[default_resource]
        (frontend_output / "root-redirect.conf").write_text(
            f"location = / {{ return 307 /{default_prefix}; }}\n"
        )
    (form_api_output / "schemas.json").write_text(
        json.dumps({name: schemas[name] for name in sorted(schemas)}, indent=2) + "\n"
    )
    (form_api_output / "data-types.json").write_text(
        json.dumps({name: data_types[name] for name in sorted(data_types)}, indent=2) + "\n"
    )
    (form_api_output / "sqlite-collections.json").write_text(
        json.dumps(sqlite_registry, indent=2, sort_keys=True) + "\n"
    )
    extraction_registry = json.dumps({
            "version": 1,
            "formats": sorted(
                extraction_formats,
                key=lambda item: (item["resourceId"], item["id"]),
            ),
        }, indent=2) + "\n"
    (processing_output / "extraction-formats.json").write_text(extraction_registry)
    (form_api_output / "extraction-formats.json").write_text(extraction_registry)
    source_registry = json.dumps({
        "version": 1,
        "formats": sorted(
            source_formats,
            key=lambda item: (item.get("id", ""), item.get("version", "")),
        ),
    }, indent=2) + "\n"
    (processing_output / "source-formats.json").write_text(source_registry)
    (form_api_output / "source-formats.json").write_text(source_registry)
    stable_contract_registry = json.dumps({
        "version": 1,
        "contracts": sorted(
            stable_contracts,
            key=lambda item: (item["id"], item["version"]),
        ),
    }, indent=2) + "\n"
    (processing_output / "stable-contracts.json").write_text(stable_contract_registry)
    (form_api_output / "stable-contracts.json").write_text(stable_contract_registry)
    assertion_registry = json.dumps({
        "version": 1,
        "sets": sorted(
            contract_assertions,
            key=lambda item: (item["resourceId"], item["id"]),
        ),
    }, indent=2) + "\n"
    (processing_output / "contract-assertions.json").write_text(assertion_registry)
    (form_api_output / "contract-assertions.json").write_text(assertion_registry)
    mapping_registry = json.dumps({
        "version": 1,
        "mappings": sorted(
            contract_mappings,
            key=lambda item: (item["resourceId"], item["id"], item["version"]),
        ),
    }, indent=2) + "\n"
    (processing_output / "contract-mappings.json").write_text(mapping_registry)
    (form_api_output / "contract-mappings.json").write_text(mapping_registry)
    (output_directory / "resources.json").write_text(json.dumps(resource_index, indent=2) + "\n")
    if cache_entries is not None:
        (output_directory / ".compile-cache.json").write_text(json.dumps({
            "version": CACHE_VERSION,
            "resources": cache_entries,
        }, indent=2) + "\n")
    write_frontend_snapshot(frontend_output)


def compile_project(project_directory: Path, output_directory: Path):
    project_directory = project_directory.resolve()
    manifest = read_json(project_directory / "project.json")
    if manifest.get("version") != 1 or not isinstance(manifest.get("resources"), list):
        raise ValueError("project.json must use version 1 and declare a resources array")
    default_resource = manifest.get("defaultResource")
    require_identifier(default_resource, "Project defaultResource")
    project_id = manifest.get("id", "project")
    contributions = []
    prefixes = {}
    for resource_ref in manifest["resources"]:
        if not isinstance(resource_ref, dict) or not isinstance(resource_ref.get("path"), str):
            raise ValueError("Each project resource must contain a path")
        prefix = resource_ref.get("prefix")
        if not isinstance(prefix, str) or not RESOURCE_PREFIX.fullmatch(prefix):
            raise ValueError(f"Invalid resource prefix: {prefix!r}")
        if prefix.split("/", 1)[0] in RESERVED_RESOURCE_PREFIXES:
            raise ValueError(f"Reserved resource prefix: {prefix}")
        if prefix in prefixes.values():
            raise ValueError(f"Duplicate resource prefix: {prefix}")
        if any(
            prefix.startswith(f"{existing}/")
            or existing.startswith(f"{prefix}/")
            for existing in prefixes.values()
        ):
            raise ValueError(f"Overlapping resource prefix: {prefix}")
        declared_path = Path(resource_ref["path"])
        resource_directory = (
            declared_path.resolve()
            if declared_path.is_absolute()
            else (project_directory / declared_path).resolve()
        )
        contribution = compile_resource(
            resource_directory, resource_ref["path"], project_id
        )
        resource_id = contribution["resource"]["id"]
        if resource_id in prefixes:
            raise ValueError(f"Duplicate resource id: {resource_id}")
        prefixes[resource_id] = prefix
        contributions.append(contribution)
    public_search = {}
    for contribution in contributions:
        frontend = contribution.get("frontend")
        routes = frontend.get("routes") if isinstance(frontend, dict) else None
        if not isinstance(routes, dict):
            continue
        resource_id = frontend["id"]
        pending = [routes["root"]]
        while pending:
            node = pending.pop()
            for name, declaration in (node.get("search") or {}).items():
                canonical = json.dumps(declaration, sort_keys=True, separators=(",", ":"))
                previous = public_search.get(name)
                if previous is not None and previous[1] != canonical:
                    resources = sorted([previous[0], resource_id])
                    raise ValueError(
                        f"Incompatible public search parameter {name!r} between resources "
                        f"{resources[0]} and {resources[1]}"
                    )
                public_search[name] = (resource_id, canonical)
            pending.extend(node.get("children") or [])
    if default_resource not in prefixes:
        raise ValueError(
            f"Project defaultResource references unknown resource: {default_resource}"
        )
    emit_compiled(
        contributions,
        output_directory,
        frontend_project={
            "defaultResource": default_resource,
            "prefixes": prefixes,
        },
    )

    snapshot = output_directory / "dbt"
    if snapshot.exists():
        shutil.rmtree(snapshot)
    for entry in manifest["resources"]:
        resource = (project_directory / entry["path"]).resolve()
        index = json.loads((resource / "index.json").read_text())
        storage = index.get("storage")
        if storage and storage["driver"] == "sqlite":
            target = snapshot / index["id"]
            shutil.copytree(resource / "dbt", target / "dbt",
                            ignore=shutil.ignore_patterns("target", "logs", "dbt_packages"))
            (target / "storage.json").write_text(json.dumps(storage))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    compile_project(args.project.resolve(), args.output.resolve())
    print(f"Compiled project {args.project} into {args.output}")


if __name__ == "__main__":
    main()
