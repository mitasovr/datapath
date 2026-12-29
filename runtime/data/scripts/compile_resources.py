#!/usr/bin/env python3
"""Compile project resources into one deterministic runtime input tree."""

import argparse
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

from contracts.worker_ui import load_ui
from contracts.configured_catalog import unique
from contracts.resource_graph import DuckDBNamespaces, application_packages, validate_dependencies
from contracts.resource_manifest import RESOURCE_FIELDS, validate_package
from contracts.slots import ApplicationSlots
from contracts.rest import rest_bindings
from contracts.connections import bindings, duckdb_storage, declaration as read_declaration
from resource_events import connector_job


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
CACHE_VERSION = 26


def read_json(path: Path, *, unique_keys=False):
    try:
        return json.loads(path.read_text(), object_pairs_hook=unique if unique_keys else None)
    except (OSError, ValueError) as error:
        raise ValueError(f"Cannot read JSON file {path}: {error}") from error


def resolve_inside(root: Path, relative: str) -> Path:
    resolved = (root / relative).resolve()
    if "rest-connections" in resolved.parts or (resolved != root and root not in resolved.parents):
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


def validate_route_tree(routes, resource_id):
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
        unknown = set(node) - {"id", "path", "index", "search", "children"}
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
    queries = index.get("queries", [])
    compiled = {"id": resource_id}
    if "ui" in index:
        compiled["ui"] = load_ui(resource_directory, index["ui"])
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

    compiled["queries"] = compiled_queries
    if compiled_routes is not None:
        compiled["routes"] = compiled_routes
    return compiled


def compile_resource(resource_directory: Path, resource_path: str, project_id: str, *, default_resource=None, index=None):
    if index is None:
        index = read_json(resource_directory / "index.json", unique_keys=True)
    validate_package(index)
    unsupported = sorted(set(index) - RESOURCE_FIELDS)
    if unsupported:
        raise ValueError(
            f"Resource manifest has unsupported fields: {', '.join(unsupported)}"
        )
    resource_id = index.get("id")
    require_identifier(resource_id, "Resource id")
    contribution = {
        "resource": {"id": resource_id, "path": resource_path, "projectId": project_id,
                     "version": index["version"], "dependencies": dict(sorted(index.get("dependencies", {}).items()))},
        "frontend": None,
        "schemas": [],
        "dataTypes": [],
        "subgraph": None,
    }
    # Keep a routable default even when the root only declares dependencies.
    if "ui" in index or resource_id == default_resource:
        contribution["frontend"] = compile_frontend_resource(resource_directory, index)

    for entry in index.get("schemas", []):
        schema_id = entry.get("id")
        require_identifier(schema_id, "Schema id")
        contribution["schemas"].append({
            "id": schema_id,
            "schema": read_json(resolve_inside(resource_directory, entry["file"])),
        })

    storage = index.get("storage")
    compiled_storage = None
    rest = rest_bindings(resource_directory, index)
    if duckdb_storage(index):
        contribution["duckdb"] = {"storage": storage}
        if rest:
            contribution["duckdb"]["rest"] = rest
        if "dataTypes" in index or rest:
            contribution["duckdb"].update(
                managed=True, ownerSchema="dp_" + resource_id, legacyPath=storage["path"],
                storage={**storage, "path": "project.duckdb"},
            )
            read_declaration(resource_directory, "dbt/dbt_project.yml", None)
            compiled_storage = {"driver": "duckdb", "path": "project.duckdb"}
    elif "storage" in index:
        if (not isinstance(storage, dict) or not {"driver", "path"} <= set(storage)
                or set(storage) - {"driver", "path", "attachments"}):
            raise ValueError(f"Resource {resource_id} storage must declare driver and path, with optional attachments")
        if storage["driver"] != "sqlite":
            raise ValueError(f"Resource {resource_id} storage driver must be sqlite or duckdb")
        storage_path = storage["path"]
        if (
            not isinstance(storage_path, str)
            or not SAFE_RELATIVE_PATH.fullmatch(storage_path)
            or any(part in ("", ".", "..") for part in storage_path.split("/"))
        ):
            raise ValueError(f"Resource {resource_id} has an invalid storage path")
        resolve_inside(resource_directory, "dbt/dbt_project.yml")
        compiled_storage = {"driver": "sqlite", "path": storage_path}
        attachments = storage.get("attachments", [])
        if not isinstance(attachments, list):
            raise ValueError(f"Resource {resource_id} attachments must be an array")
        for name in attachments:
            require_identifier(name, "SQLite attachment")
            if name.lower() in {"main", "temp", resource_id.lower()}:
                raise ValueError(f"Resource {resource_id} has invalid attachment {name}")
        if len({name.lower() for name in attachments}) != len(attachments):
            raise ValueError(f"Resource {resource_id} has duplicate attachments")
        event_source = index.get("eventSource")
        if "eventSource" in index:
            require_identifier(event_source, "Event source view")
        triggers = index.get("triggers", [])
        if not isinstance(triggers, list) or len(triggers) > 1:
            raise ValueError(f"Resource {resource_id} may declare one file.ready trigger")
        for trigger in triggers:
            if (not isinstance(trigger, dict) or set(trigger) != {"event", "action", "attributes"}
                    or trigger["event"] != "file.ready" or trigger["action"] != "dbt"
                    or not isinstance(trigger["attributes"], dict)
                    or set(trigger["attributes"]) != {"select"}
                    or not isinstance(trigger["attributes"]["select"], str)
                    or not trigger["attributes"]["select"].strip()):
                raise ValueError(f"Resource {resource_id} has an invalid dbt trigger")
        if attachments or event_source or triggers:
            contribution["dbtEvents"] = {
                "attachments": attachments, "eventSource": event_source, "triggers": triggers,
            }
    elif "eventSource" in index or "triggers" in index:
        raise ValueError(f"Resource {resource_id} requires SQLite storage for events")

    connections = bindings(resource_directory, index)
    for binding in connections.values():
        manifest = binding["manifest"]
        if isinstance(manifest, str):
            try:
                binding.update(connector_job(manifest, binding.get("config", {}), "describe"))
            except FileNotFoundError:
                # Offline compilation without the optional connector environment.
                pass
    if connections:
        contribution["dbtEvents"].update(projectId=project_id, connections=connections)

    declarations = index.get("dataTypes", [])
    if not isinstance(declarations, list):
        raise ValueError(f"Resource {resource_id} dataTypes must be an array")
    for declaration in declarations:
        if not isinstance(declaration, dict) or set(declaration) - {
            "type", "table", "schema", "writeCheck"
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
        contribution["dataTypes"].append(compiled_data_type)

    hasura_path = index.get("hasura")
    if hasura_path:
        subgraph = read_json(resolve_inside(resource_directory, hasura_path))
        name = subgraph.get("name")
        require_identifier(name, "Hasura subgraph name")
        if not isinstance(subgraph.get("objects"), list):
            raise ValueError(f"Hasura subgraph {name} must contain an objects array")
        contribution["subgraph"] = subgraph
        if "duckdb" in contribution:
            links = [obj["definition"] for obj in subgraph["objects"] if obj.get("kind") == "DataConnectorLink"]
            if len(links) != 1:
                raise ValueError("DuckDB requires one data connector link")
            link = links[0]
            link["url"] = {"singleUrl": {"value": f"http://duckdb-connector:3000/ndc/{resource_id}"}}
            contribution["duckdb"]["schema"] = link["schema"]
    if compiled_storage is not None and compiled_storage["driver"] == "sqlite":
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
    """Reject schema collisions and relationships crossing resource boundaries."""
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
            definition = item.get("definition", {})
            if item.get("kind") == "Relationship":
                target = definition.get("target", {})
                for kind in ("model", "command"):
                    destination = (target.get(kind) or {}).get("subgraph")
                    if destination is not None and destination != subgraph["name"]:
                        raise ValueError(
                            f"Subgraph {subgraph['name']} relationship {definition.get('name')} "
                            f"cannot target subgraph {destination}"
                        )
            graphql = definition.get("graphql", {})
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
    subgraphs = {}
    resource_index = []
    frontend_resources = []
    schemas = {}
    data_types = {}
    sqlite_registry = {}
    resource_ids = set()
    namespaces = DuckDBNamespaces()
    for contribution in contributions:
        resource = contribution["resource"]
        resource_id = resource["id"]
        if resource_id in resource_ids:
            raise ValueError(f"Duplicate resource id across projects: {resource_id}")
        resource_ids.add(resource_id)
        spec = contribution.get("duckdb", {})
        if spec.get("managed"):
            namespaces.managed(resource_id)
            for connection, mount in spec.get("rest", {}).items():
                namespaces.mount(resource_id, connection, mount["schema"])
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
            declarations = data_types.setdefault(name, {})
            if declarations and any(d["storage"]["driver"] == "duckdb" for d in [data_type, *declarations.values()]):
                raise ValueError(f"DuckDB form type must have a single owner: {name}")
            if resource_id in declarations:
                raise ValueError(f"Duplicate data type: {resource_id}:{name}")
            declarations[resource_id] = data_type
        if "sqliteCollections" in contribution:
            sqlite_registry[resource_id] = contribution["sqliteCollections"]
        subgraph = contribution["subgraph"]
        if subgraph:
            name = subgraph["name"]
            if name in subgraphs:
                raise ValueError(f"Duplicate Hasura subgraph name: {name}")
            subgraphs[name] = subgraph

    if not subgraphs and not frontend_resources:
        raise ValueError("The project declares neither a UI nor a Hasura subgraph")
    validate_composition(subgraphs)
    sorted_frontend = sorted(frontend_resources, key=lambda item: item["id"])
    if output_directory.exists():
        shutil.rmtree(output_directory)
    hasura_output = output_directory / "hasura"
    frontend_output = output_directory / "frontend"
    form_api_output = output_directory / "form-api"
    hasura_output.mkdir(parents=True)
    for item in contributions:
        if "duckdb" in item:
            target = output_directory / "duckdb" / item["resource"]["id"]
            target.parent.mkdir(exist_ok=True)
            spec = dict(item["duckdb"])
            if spec.get("managed"):
                spec["journals"] = {
                    entry["type"]: {"table": entry["table"],
                                    "columns": sorted(set(entry["schema"]["properties"]) - {"type"})}
                    for entry in item.get("dataTypes", [])
                }
            target.with_suffix(".json").write_text(json.dumps(spec, sort_keys=True))
    (frontend_output / "resources").mkdir(parents=True)
    form_api_output.mkdir(parents=True)

    (hasura_output / "subgraphs.json").write_text(
        json.dumps([subgraphs[name] for name in sorted(subgraphs)], indent=2) + "\n"
    )
    # Form API fans out matching types. Only a unique owner may write from a Worker.
    worker_types = {}
    for name, declarations in data_types.items():
        if len(declarations) == 1:
            worker_types.setdefault(next(iter(declarations)), []).append(name)
    rest_resources = {item["resource"]["id"] for item in contributions if item.get("duckdb", {}).get("rest")}
    for resource in sorted_frontend:
        if resource["id"] in worker_types:
            resource = {**resource, "workerFormTypes": sorted(worker_types[resource["id"]])}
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
    slot_registry = (frontend_project or {}).get("slotRegistry")
    (frontend_output / "index.json").write_text(json.dumps({
        "defaultResource": default_resource,
        **({"slotRegistry": slot_registry} if slot_registry else {}),
        **({"applicationIds": sorted(resource_ids)} if resource_prefixes.get(default_resource) == "" else {}),
        "graphqlResources": {
            f"{subgraph['name']}__{subgraph['graphql']['scope']}__": {"id": contribution["resource"]["id"], "scope": subgraph["graphql"]["scope"]}
            for contribution in contributions if (subgraph := contribution["subgraph"])
        },
        "resources": [
            {
                "id": resource["id"],
                "label": resource["id"],
                **({"restConnections": True} if resource["id"] in rest_resources else {}),
                "file": f"resources/{resource['id']}.json",
                **({
                    "prefix": resource_prefixes[resource["id"]],
                    "isDefault": resource["id"] == default_resource,
                } if frontend_project is not None else {}),
            }
            for resource in sorted_frontend
        ],
    }, indent=2) + "\n")
    if resource_prefixes.get(default_resource):
        default_prefix = resource_prefixes[default_resource]
        (frontend_output / "root-redirect.conf").write_text(
            f"location = / {{ return 307 /{default_prefix}; }}\n"
        )
    (form_api_output / "schemas.json").write_text(
        json.dumps({name: schemas[name] for name in sorted(schemas)}, indent=2) + "\n"
    )
    form_registry = {}
    for name, declarations in data_types.items():
        for resource_id, declaration in declarations.items():
            key = name if len(declarations) == 1 else f"{resource_id}:{name}"
            form_registry[key] = declaration
    (form_api_output / "data-types.json").write_text(
        json.dumps({key: form_registry[key] for key in sorted(form_registry)}, indent=2) + "\n"
    )
    (form_api_output / "sqlite-collections.json").write_text(
        json.dumps(sqlite_registry, indent=2, sort_keys=True) + "\n"
    )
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
            resource_directory, resource_ref["path"], project_id, default_resource=default_resource
        )
        resource_id = contribution["resource"]["id"]
        if resource_id in prefixes:
            raise ValueError(f"Duplicate resource id: {resource_id}")
        fields = resource_ref.get("workerQueryFields", [])
        if (not isinstance(fields, list)
                or any(not isinstance(field, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", field) for field in fields)
                or len(fields) != len(set(fields))):
            raise ValueError("workerQueryFields must list unique GraphQL field names")
        if fields and contribution.get("frontend"):
            contribution["frontend"]["workerQueryFields"] = fields
        prefixes[resource_id] = prefix
        contributions.append(contribution)
    validate_dependencies({item["resource"]["id"]: item["resource"] for item in contributions})
    sqlite_resources = {item["resource"]["id"] for item in contributions if "sqliteCollections" in item}
    event_registry = {}
    for item in contributions:
        if "dbtEvents" in item:
            resource_id = item["resource"]["id"]
            config = item["dbtEvents"]
            for name in config["attachments"]:
                if name not in sqlite_resources:
                    raise ValueError(f"Resource {resource_id} attaches unknown SQLite resource: {name}")
            event_registry[resource_id] = config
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

    sources = [(project_directory / entry["path"]).resolve() for entry in manifest["resources"]]
    copy_storage_models(((path, read_json(path / "index.json", unique_keys=True)) for path in sources),
                        output_directory, event_registry)


def compile_application(resource: Path, output_directory: Path, resource_id: str, instance: str, store=None):
    """Compile the root and its dependencies in deployment order without project grants."""
    packages = application_packages(resource, store)
    if packages[-1][1]["id"] != resource_id:
        raise ValueError("Resource identity changed")
    target = output_directory.resolve()
    contributions = []
    events = {}
    prefixes = {}
    for directory, index in packages:
        if target.is_relative_to(directory) or directory.is_relative_to(target):
            raise ValueError("Resource and compiled output must be separate")
        key = index["id"]
        item = application_contribution(directory, index, instance, resource_id)
        contributions.append(item)
        prefixes[key] = "" if key == resource_id else key
        if "dbtEvents" in item:
            events[key] = item["dbtEvents"]
    emit_compiled(contributions, output_directory, frontend_project={
        "defaultResource": resource_id, "prefixes": prefixes,
        "slotRegistry": ApplicationSlots(resource_id, {index["id"]: index for _, index in packages}).registry,
    })
    copy_storage_models(packages, output_directory, events, link=True)


def application_contribution(resource, index, instance, root):
    resource_id = index["id"]
    models = resource / "dbt"
    if models.is_symlink() or any(item.is_symlink() for item in models.rglob("*")):
        raise ValueError("Resource dbt files cannot be symbolic links")
    item = compile_resource(resource, str(resource), instance, default_resource=root, index=index)
    if item["resource"]["id"] != resource_id:
        raise ValueError("Resource changed during compilation")
    for obj in (item["subgraph"] or {}).get("objects", []):
        if obj.get("kind") == "DataConnectorLink":
            driver = index.get("storage", {}).get("driver")
            endpoint = f"http://{driver}-connector:3000/ndc/{resource_id}"
            if driver not in {"sqlite", "duckdb"} or obj["definition"].get("url") != {"singleUrl": {"value": endpoint}}:
                raise ValueError("Data connector must belong to this resource")
    return item


def copy_storage_models(entries, output_directory, event_registry, *, link=False):
    snapshot = output_directory / "dbt"
    duckdb_snapshot = output_directory / "duckdb-dbt"
    for directory in (snapshot, duckdb_snapshot):
        if directory.exists():
            shutil.rmtree(directory)
    for resource, index in entries:
        storage = index.get("storage")
        if storage and (storage["driver"] == "sqlite" or "dataTypes" in index or "restConnections" in index):
            target = (snapshot if storage["driver"] == "sqlite" else duckdb_snapshot) / index["id"]
            if link:
                target.mkdir(parents=True, exist_ok=True)
                (target / "dbt").symlink_to(resource / "dbt", target_is_directory=True)
            else:
                shutil.copytree(resource / "dbt", target / "dbt",
                            ignore=shutil.ignore_patterns("target", "logs", "dbt_packages", "rest-connections"))
            (target / "storage.json").write_text(json.dumps(storage))
    if event_registry:
        (snapshot / "events.json").write_text(json.dumps(event_registry))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    compile_project(args.project.resolve(), args.output.resolve())
    print(f"Compiled project {args.project} into {args.output}")


if __name__ == "__main__":
    main()
