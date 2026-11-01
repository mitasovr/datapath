#!/usr/bin/env python3
"""Compile project resources into one deterministic runtime input tree."""

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path
import sys


RUNTIME = Path(__file__).resolve().parents[2]
if str(RUNTIME) not in sys.path:
    sys.path.insert(0, str(RUNTIME))

from contracts.action_context import iter_interface_actions, validate_interface_action_context


IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")
ROUTE_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
ROUTE_PATH = re.compile(
    r"^(?!(?:.*/)?\.{1,2}(?:/|$))(?:[A-Za-z0-9._-]+|:[A-Za-z][A-Za-z0-9_]*)(?:/(?:[A-Za-z0-9._-]+|:[A-Za-z][A-Za-z0-9_]*))*$"
)
SAFE_RELATIVE_PATH = re.compile(r"^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$")
CACHE_VERSION = 5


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

    def visit(node):
        if not isinstance(node, dict):
            raise ValueError(f"Resource {resource_id} route node must be an object")
        unknown = set(node) - {"id", "path", "index", "interface", "mount", "children"}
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
        mount = node.get("mount")
        if mount is not None:
            if (
                not isinstance(mount, dict)
                or set(mount) != {"dependency"}
                or not isinstance(mount.get("dependency"), str)
                or not ROUTE_IDENTIFIER.fullmatch(mount["dependency"])
            ):
                raise ValueError(
                    f"Resource {resource_id} route {route_id} has an invalid mount"
                )
            if index or interface_id is not None or "children" in node:
                raise ValueError(
                    f"Resource {resource_id} mount route {route_id} cannot declare "
                    "index, interface, or children"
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
            visit(child)

    visit(routes["root"])
    return routes


def compile_frontend_resource(resource_directory: Path, index):
    resource_id = index["id"]
    interfaces = index.get("interfaces", [])
    queries = index.get("queries", [])
    visualizations = index.get("visualizations", [])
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
        compiled_interface = read_json(
            resolve_inside(resource_directory, entry["file"])
        )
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
    dependencies = {}
    for dependency in index.get("dependencies", []):
        if (
            not isinstance(dependency, dict)
            or set(dependency) != {"alias", "resource"}
        ):
            raise ValueError(f"Resource {resource_id} has an invalid dependency")
        alias = dependency.get("alias")
        target = dependency.get("resource")
        require_route_identifier(alias, "Dependency alias")
        require_identifier(target, "Dependency resource")
        if alias in dependencies:
            raise ValueError(f"Resource {resource_id} has duplicate dependency alias {alias}")
        dependencies[alias] = target

    route_ids = set()
    if compiled_routes:
        def collect_route_ids(node):
            route_ids.add(node["id"])
            for child in node.get("children", []):
                collect_route_ids(child)
        collect_route_ids(compiled_routes["root"])
    route_exports = {}
    for route_export in index.get("routeExports", []):
        if (
            not isinstance(route_export, dict)
            or set(route_export) != {"id", "route"}
        ):
            raise ValueError(f"Resource {resource_id} has an invalid route export")
        export_id = route_export.get("id")
        route_id = route_export.get("route")
        require_route_identifier(export_id, "Route export id")
        require_route_identifier(route_id, "Exported route id")
        if export_id in route_exports:
            raise ValueError(f"Resource {resource_id} has duplicate route export {export_id}")
        if route_id not in route_ids:
            raise ValueError(
                f"Resource {resource_id} exports unknown route {route_id}"
            )
        route_exports[export_id] = route_id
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

    compiled_visualizations = {}
    for entry in visualizations:
        visualization_id = entry.get("id")
        require_identifier(visualization_id, "Visualization id")
        declaration_path = resolve_inside(resource_directory, entry["file"])
        declaration = read_json(declaration_path)
        if declaration.get("id") != visualization_id:
            raise ValueError(
                f"Visualization id mismatch in resource {resource_id}: {visualization_id}"
            )
        query_id = declaration.get("data", {}).get("queryId")
        if query_id not in compiled_queries:
            raise ValueError(
                f"Visualization {visualization_id} references unknown query {query_id}"
            )
        spec_reference = declaration.get("spec", {}).get("$file")
        if not isinstance(spec_reference, str):
            raise ValueError(f"Visualization {visualization_id} requires spec.$file")
        compiled = dict(declaration)
        compiled["spec"] = read_json(resolve_inside(declaration_path.parent, spec_reference))
        compiled_visualizations[visualization_id] = compiled

    compiled = {
        "id": resource_id,
        "interface": compiled_interfaces[interface_entry["id"]],
        "interfaces": compiled_interfaces,
        "queries": compiled_queries,
        "visualizations": compiled_visualizations,
    }
    if compiled_routes is not None:
        compiled["routes"] = compiled_routes
    if dependencies:
        compiled["dependencies"] = dependencies
    if route_exports:
        compiled["routeExports"] = route_exports
    return compiled


def validate_frontend_composition(frontend_resources):
    resources = {resource["id"]: resource for resource in frontend_resources}
    mount_graph = {resource_id: set() for resource_id in resources}

    for resource_id, resource in resources.items():
        dependencies = resource.get("dependencies", {})
        dependency_mounts = {alias: [] for alias in dependencies}
        for alias, target in dependencies.items():
            if target not in resources:
                raise ValueError(
                    f"Resource {resource_id} dependency {alias} references unknown resource {target}"
                )

        def visit(node):
            mount = node.get("mount")
            if mount:
                alias = mount["dependency"]
                if alias not in dependencies:
                    raise ValueError(
                        f"Resource {resource_id} mount {node['id']} references unknown dependency {alias}"
                    )
                mount_graph[resource_id].add(dependencies[alias])
                dependency_mounts[alias].append(node["id"])
            for child in node.get("children", []):
                visit(child)

        if resource.get("routes"):
            visit(resource["routes"]["root"])

        for interface_id, interface in resource.get("interfaces", {}).items():
            for element_id, _component, prop, action, _context in iter_interface_actions(interface):
                if not isinstance(action, dict) or action.get("type") != "navigate":
                    continue
                target = action.get("to")
                if not isinstance(target, dict) or "dependency" not in target:
                    continue
                alias = target.get("dependency")
                if alias not in dependencies:
                    raise ValueError(
                        f"Resource {resource_id} interface {interface_id} element {element_id} "
                        f"prop {prop} references unknown dependency {alias}"
                    )
                dependency_resource = resources.get(dependencies[alias])
                export_id = target.get("route")
                if export_id not in (dependency_resource or {}).get("routeExports", {}):
                    raise ValueError(
                        f"Resource {resource_id} action references unknown export {export_id} "
                        f"on dependency {alias}"
                    )
                mounts = dependency_mounts.get(alias, [])
                selected_mount = target.get("mount")
                if selected_mount is not None and selected_mount not in mounts:
                    raise ValueError(
                        f"Resource {resource_id} action references unknown mount {selected_mount} "
                        f"for dependency {alias}"
                    )
                if selected_mount is None and len(mounts) != 1:
                    raise ValueError(
                        f"Resource {resource_id} action dependency {alias} requires an explicit mount"
                    )

    visiting = set()
    visited = set()

    def check_cycle(resource_id, path):
        if resource_id in visiting:
            cycle = " -> ".join([*path, resource_id])
            raise ValueError(f"Resource mount cycle detected: {cycle}")
        if resource_id in visited:
            return
        visiting.add(resource_id)
        for target in sorted(mount_graph[resource_id]):
            check_cycle(target, [*path, resource_id])
        visiting.remove(resource_id)
        visited.add(resource_id)

    for resource_id in sorted(resources):
        check_cycle(resource_id, [])


def resource_fingerprint(resource_directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(item for item in resource_directory.rglob("*") if item.is_file()):
        digest.update(str(path.relative_to(resource_directory)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def compile_resource(resource_directory: Path, resource_path: str, project_id: str):
    index = read_json(resource_directory / "index.json")
    resource_id = index.get("id")
    require_identifier(resource_id, "Resource id")
    contribution = {
        "resource": {"id": resource_id, "path": resource_path, "projectId": project_id},
        "frontend": None,
        "plugins": [],
        "connections": [],
        "schemas": [],
        "dataTypes": [],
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

    storage = index.get("storage")
    compiled_storage = None
    if isinstance(storage, dict):
        storage_path = storage.get("path")
        if (
            not isinstance(storage_path, str)
            or not SAFE_RELATIVE_PATH.fullmatch(storage_path)
            or any(part in ("", ".", "..") for part in storage_path.split("/"))
        ):
            raise ValueError(f"Resource {resource_id} has an invalid storage path")
        compiled_storage = {
            "driver": storage.get("driver"),
            "path": storage_path,
            "views": [],
        }
        for view in storage.get("views", []):
            view_id = view.get("id")
            require_identifier(view_id, "Storage view id")
            compiled_storage["views"].append({
                "name": view_id,
                "query": resolve_inside(resource_directory, view["file"]).read_text().strip(),
            })
    for relative in index.get("dataTypes", []):
        declaration_path = resolve_inside(resource_directory, relative)
        declaration = read_json(declaration_path)
        data_type = declaration.get("type")
        require_identifier(data_type, "Data type")
        table = declaration.get("table")
        require_identifier(table, "Data type table")
        schema_reference = declaration.get("schema")
        if not isinstance(schema_reference, str):
            raise ValueError(f"Data type {data_type} requires schema")
        if not isinstance(storage, dict):
            raise ValueError(f"Resource {resource_id} requires storage for data types")
        contribution["dataTypes"].append({
            "type": data_type,
            "table": table,
            "resourceId": resource_id,
            "storage": compiled_storage,
            "schema": read_json(resolve_inside(resource_directory, schema_reference)),
        })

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
    return contribution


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


def emit_compiled(contributions, output_directory: Path, cache_entries=None):
    plugins = {}
    connections = {}
    subgraphs = {}
    resource_index = []
    frontend_resources = []
    sql_entries = []
    schemas = {}
    data_types = {}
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
    validate_frontend_composition(sorted_frontend)

    if output_directory.exists():
        shutil.rmtree(output_directory)
    steampipe_output = output_directory / "steampipe"
    hasura_output = output_directory / "hasura"
    frontend_output = output_directory / "frontend"
    form_api_output = output_directory / "form-api"
    steampipe_output.mkdir(parents=True)
    hasura_output.mkdir(parents=True)
    (frontend_output / "resources").mkdir(parents=True)
    form_api_output.mkdir(parents=True)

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
    (frontend_output / "index.json").write_text(json.dumps({
        "defaultResource": sorted_frontend[0]["id"] if sorted_frontend else None,
        "resources": [
            {"id": resource["id"], "file": f"resources/{resource['id']}.json"}
            for resource in sorted_frontend
        ],
    }, indent=2) + "\n")
    (form_api_output / "schemas.json").write_text(
        json.dumps({name: schemas[name] for name in sorted(schemas)}, indent=2) + "\n"
    )
    (form_api_output / "data-types.json").write_text(
        json.dumps({name: data_types[name] for name in sorted(data_types)}, indent=2) + "\n"
    )
    (output_directory / "resources.json").write_text(json.dumps(resource_index, indent=2) + "\n")
    if cache_entries is not None:
        (output_directory / ".compile-cache.json").write_text(json.dumps({
            "version": CACHE_VERSION,
            "resources": cache_entries,
        }, indent=2) + "\n")


def compile_project(project_directory: Path, output_directory: Path):
    project_directory = project_directory.resolve()
    manifest = read_json(project_directory / "project.json")
    if manifest.get("version") != 1 or not isinstance(manifest.get("resources"), list):
        raise ValueError("project.json must use version 1 and declare a resources array")
    project_id = manifest.get("id", "project")
    contributions = []
    for resource_ref in manifest["resources"]:
        if not isinstance(resource_ref, dict) or not isinstance(resource_ref.get("path"), str):
            raise ValueError("Each project resource must contain a path")
        resource_directory = (project_directory / resource_ref["path"]).resolve()
        if resource_directory != project_directory and project_directory not in resource_directory.parents:
            raise ValueError(f"Resource path escapes project directory: {resource_ref['path']}")
        contributions.append(
            compile_resource(resource_directory, resource_ref["path"], project_id)
        )
    emit_compiled(contributions, output_directory)


def compile_projects(project_directories: list[Path], output_directory: Path):
    projects = [path.resolve() for path in project_directories]
    if not projects:
        raise ValueError("At least one project is required")
    previous_cache = {}
    cache_path = output_directory / ".compile-cache.json"
    if cache_path.exists():
        try:
            cached = read_json(cache_path)
            if cached.get("version") == CACHE_VERSION:
                previous_cache = cached.get("resources", {})
        except ValueError:
            previous_cache = {}

    contributions = []
    cache_entries = {}
    project_ids = set()
    rebuilt = 0
    reused = 0
    for project in projects:
        manifest = read_json(project / "project.json")
        project_id = manifest.get("id")
        if not isinstance(project_id, str) or not project_id:
            raise ValueError(f"Project has no valid id: {project}")
        if project_id in project_ids:
            raise ValueError(f"Duplicate project id across sources: {project_id}")
        project_ids.add(project_id)
        for resource_ref in manifest.get("resources", []):
            if not isinstance(resource_ref, dict) or not isinstance(resource_ref.get("path"), str):
                raise ValueError(f"Invalid resource entry in project {project_id}")
            resource_directory = (project / resource_ref["path"]).resolve()
            if resource_directory != project and project not in resource_directory.parents:
                raise ValueError(f"Resource path escapes project {project_id}: {resource_ref['path']}")
            fingerprint = resource_fingerprint(resource_directory)
            index = read_json(resource_directory / "index.json")
            resource_id = index.get("id")
            require_identifier(resource_id, "Resource id")
            key = f"{project_id}:{resource_id}"
            cached_entry = previous_cache.get(key, {})
            if cached_entry.get("fingerprint") == fingerprint:
                contribution = cached_entry["contribution"]
                reused += 1
            else:
                contribution = compile_resource(
                    resource_directory, resource_ref["path"], project_id
                )
                rebuilt += 1
            contributions.append(contribution)
            cache_entries[key] = {
                "fingerprint": fingerprint,
                "contribution": contribution,
            }

    candidate = output_directory.parent / f".{output_directory.name}.candidate"
    backup = output_directory.parent / f".{output_directory.name}.previous"
    shutil.rmtree(candidate, ignore_errors=True)
    shutil.rmtree(backup, ignore_errors=True)
    emit_compiled(contributions, candidate, cache_entries)
    if output_directory.exists():
        output_directory.replace(backup)
    try:
        candidate.replace(output_directory)
    except Exception:
        if backup.exists() and not output_directory.exists():
            backup.replace(output_directory)
        raise
    shutil.rmtree(backup, ignore_errors=True)
    print(f"Resource compilation: {rebuilt} rebuilt, {reused} reused")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True, type=Path, action="append")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    compile_projects(args.project, args.output)
    print(f"Compiled {len(args.project)} project source(s) into {args.output}")


if __name__ == "__main__":
    main()
