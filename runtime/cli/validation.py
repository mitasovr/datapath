"""Dependency-free semantic validation for Datapath project declarations."""

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import sys


RUNTIME = Path(__file__).resolve().parents[1]
if str(RUNTIME) not in sys.path:
    sys.path.insert(0, str(RUNTIME))

from contracts.action_context import validate_interface_action_context


IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
PROJECT_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
ROUTE_PATH = re.compile(
    r"^(?!(?:.*/)?\.{1,2}(?:/|$))(?:[A-Za-z0-9._-]+|:[A-Za-z][A-Za-z0-9_]*)(?:/(?:[A-Za-z0-9._-]+|:[A-Za-z][A-Za-z0-9_]*))*$"
)
UI_COMPONENTS = {
    "TwoColumnLayout", "Sidebar", "Navigation", "NavigationGroup",
    "NavigationItem", "Main", "Card", "Visualization", "DataTable", "TodoList", "Query", "Text", "ForEach",
    "Form", "TextInput", "FileInput", "HiddenInput", "SubmitButton", "TodoSummary", "TodoItems",
    "EmptyState",
    "Outlet",
}


@dataclass(frozen=True)
class Diagnostic:
    severity: str
    code: str
    file: str
    message: str
    hint: str | None = None


class Report:
    def __init__(self, project: Path):
        self.project = project
        self.diagnostics: list[Diagnostic] = []
        self.checked_files: set[Path] = set()

    def add(self, severity, code, file, message, hint=None):
        path = Path(file)
        try:
            display = str(path.resolve().relative_to(self.project.parent.resolve()))
        except ValueError:
            display = str(path)
        self.diagnostics.append(Diagnostic(severity, code, display, message, hint))

    def error(self, code, file, message, hint=None):
        self.add("error", code, file, message, hint)

    @property
    def errors(self):
        return sum(item.severity == "error" for item in self.diagnostics)

    @property
    def warnings(self):
        return sum(item.severity == "warning" for item in self.diagnostics)

    def as_json(self):
        return {
            "valid": self.errors == 0,
            "project": str(self.project),
            "summary": {
                "errors": self.errors,
                "warnings": self.warnings,
                "checkedFiles": len(self.checked_files),
            },
            "diagnostics": [asdict(item) for item in self.diagnostics],
        }


def read_json(path: Path, report: Report):
    report.checked_files.add(path)
    if not path.is_file():
        report.error("DP001", path, "Referenced file does not exist.")
        return None
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as error:
        report.error(
            "DP002", path,
            f"Invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}",
            "Fix the JSON syntax and run validate again.",
        )
        return None


def resolve_inside(root: Path, relative, report: Report, source: Path):
    if not isinstance(relative, str) or not relative:
        report.error("DP003", source, "File reference must be a non-empty string.")
        return None
    resolved = (root / relative).resolve()
    if resolved != root.resolve() and root.resolve() not in resolved.parents:
        report.error("DP004", source, f"File reference escapes its resource: {relative}")
        return None
    return resolved


def require_identifier(value, label, path, report):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        report.error(
            "DP005", path,
            f"{label} must match {IDENTIFIER.pattern}: {value!r}",
        )
        return False
    return True


def reject_unknown(value, allowed, path, report, label):
    for key in sorted(set(value) - set(allowed)):
        report.error("DP060", path, f"Unknown {label} field: {key}")


def validate_file_entries(value, label, resource, index_file, report):
    entries = {}
    if not isinstance(value, list):
        report.error("DP006", index_file, f"{label} must be an array.")
        return entries
    for position, entry in enumerate(value):
        if not isinstance(entry, dict):
            report.error("DP007", index_file, f"{label}[{position}] must be an object.")
            continue
        item_id = entry.get("id")
        if not require_identifier(item_id, f"{label}[{position}].id", index_file, report):
            continue
        if item_id in entries:
            report.error("DP008", index_file, f"Duplicate {label} id: {item_id}")
            continue
        path = resolve_inside(resource, entry.get("file"), report, index_file)
        if path:
            if not path.is_file():
                report.error("DP001", path, "Referenced file does not exist.")
            else:
                report.checked_files.add(path)
            entries[item_id] = path
    return entries


def validate_env_references(value, path, report):
    if isinstance(value, list):
        for item in value:
            validate_env_references(item, path, report)
    elif isinstance(value, dict):
        if set(value) == {"$env"}:
            name = value["$env"]
            if not isinstance(name, str) or not name:
                report.error("DP030", path, "$env must name a non-empty environment variable.")
            elif not os.environ.get(name):
                report.error(
                    "DP031", path, f"Required environment variable is not set: {name}",
                    "Set the variable outside committed JSON before starting the runtime.",
                )
        else:
            for item in value.values():
                validate_env_references(item, path, report)


def validate_route_tree(value, interfaces, path, report):
    if not isinstance(value, dict):
        report.error("DP061", path, "Routing declaration must be an object.")
        return
    reject_unknown(value, {"version", "root"}, path, report, "routing declaration")
    if value.get("version") != 1:
        report.error("DP061", path, "Routing declaration must use version 1.")
    root = value.get("root")
    if not isinstance(root, dict):
        report.error("DP061", path, "Routing declaration root must be an object.")
        return

    route_ids = set()

    def visit(node):
        if not isinstance(node, dict):
            report.error("DP061", path, "Route node must be an object.")
            return
        for key in sorted(set(node) - {"id", "path", "index", "interface", "mount", "children"}):
            report.error("DP061", path, f"Unknown route field: {key}")

        route_id = node.get("id")
        if not isinstance(route_id, str) or not IDENTIFIER.fullmatch(route_id):
            report.error("DP061", path, f"Invalid route id: {route_id!r}")
        elif route_id in route_ids:
            report.error("DP061", path, f"Duplicate route id: {route_id}")
        else:
            route_ids.add(route_id)

        route_path = node.get("path")
        if route_path is not None and (
            not isinstance(route_path, str) or not ROUTE_PATH.fullmatch(route_path)
        ):
            report.error("DP061", path, f"Route {route_id!r} must use a valid relative path.")

        index = node.get("index")
        if index is not None and index is not True:
            report.error("DP061", path, f"Route {route_id!r} index must be true.")

        interface_id = node.get("interface")
        if interface_id is not None and interface_id not in interfaces:
            report.error(
                "DP061", path,
                f"Route {route_id!r} references unknown interface: {interface_id!r}",
            )

        mount = node.get("mount")
        if mount is not None:
            if (
                not isinstance(mount, dict)
                or set(mount) != {"dependency"}
                or not isinstance(mount.get("dependency"), str)
                or not IDENTIFIER.fullmatch(mount["dependency"])
            ):
                report.error("DP063", path, f"Route {route_id!r} has an invalid mount.")
            if index or interface_id is not None or "children" in node:
                report.error(
                    "DP063", path,
                    f"Mount route {route_id!r} cannot declare index, interface, or children.",
                )

        children = node.get("children", [])
        if not isinstance(children, list):
            report.error("DP061", path, f"Route {route_id!r} children must be an array.")
            return
        if index and (route_path is not None or "children" in node):
            report.error(
                "DP061", path,
                f"Index route {route_id!r} cannot declare path or children.",
            )

        dynamic_parameters = [
            segment for segment in (route_path or "").split("/")
            if segment.startswith(":")
        ]
        if len(set(dynamic_parameters)) != len(dynamic_parameters):
            report.error(
                "DP061", path,
                f"Route {route_id!r} repeats a dynamic parameter.",
            )

        index_count = sum(
            isinstance(child, dict) and child.get("index") is True
            for child in children
        )
        if index_count > 1:
            report.error("DP061", path, f"Route {route_id!r} has multiple index routes.")

        sibling_paths = {}
        for child in children:
            if isinstance(child, dict) and isinstance(child.get("path"), str):
                normalized = "/".join(
                    ":" if segment.startswith(":") else segment
                    for segment in child["path"].split("/")
                )
                if normalized in sibling_paths:
                    report.error(
                        "DP061", path,
                        f"Routes {sibling_paths[normalized]!r} and {child.get('id')!r} "
                        "have a colliding sibling path.",
                    )
                else:
                    sibling_paths[normalized] = child.get("id")
            visit(child)

    visit(root)


def validate_resource(resource: Path, report: Report):
    index_file = resource / "index.json"
    index = read_json(index_file, report)
    if not isinstance(index, dict):
        return None
    if index.get("version") != 1:
        report.error("DP010", index_file, "Resource version must be 1.")
    reject_unknown(
        index,
        {"version", "id", "entrypoint", "interfaces", "queries", "routing", "routeExports", "dependencies", "schemas", "storage", "dataTypes", "visualizations", "steampipe", "sql", "hasura"},
        index_file,
        report,
        "resource manifest",
    )
    resource_id = index.get("id")
    require_identifier(resource_id, "Resource id", index_file, report)

    interfaces = validate_file_entries(index.get("interfaces"), "interfaces", resource, index_file, report)
    queries = validate_file_entries(index.get("queries"), "queries", resource, index_file, report)
    for position, entry in enumerate(index.get("queries", [])):
        if not isinstance(entry, dict):
            continue
        reject_unknown(
            entry, {"id", "file", "smokeVariables"}, index_file, report,
            f"queries[{position}]",
        )
        if "smokeVariables" in entry and not isinstance(entry["smokeVariables"], dict):
            report.error(
                "DP060", index_file,
                f"queries[{position}].smokeVariables must be an object.",
            )
    schemas = validate_file_entries(index.get("schemas", []), "schemas", resource, index_file, report)
    visualizations = validate_file_entries(index.get("visualizations"), "visualizations", resource, index_file, report)
    entrypoint = index.get("entrypoint")
    entrypoint_id = entrypoint.get("interface") if isinstance(entrypoint, dict) else None
    if entrypoint_id not in interfaces:
        report.error("DP011", index_file, f"Unknown entrypoint interface: {entrypoint_id!r}")

    routes = None
    routing = index.get("routing")
    if routing is not None:
        if not isinstance(routing, dict):
            report.error("DP061", index_file, "routing must be an object.")
        else:
            reject_unknown(routing, {"file"}, index_file, report, "routing")
            routing_path = resolve_inside(resource, routing.get("file"), report, index_file)
            if routing_path:
                routes = read_json(routing_path, report)
                validate_route_tree(routes, interfaces, routing_path, report)

    for schema_id, path in schemas.items():
        value = read_json(path, report)
        if not isinstance(value, dict):
            report.error("DP060", path, f"JSON Schema {schema_id!r} must be an object.")

    storage = index.get("storage")
    data_types = index.get("dataTypes", [])
    if storage is not None:
        if not isinstance(storage, dict):
            report.error("DP060", index_file, "storage must be an object.")
        else:
            reject_unknown(storage, {"driver", "path", "views"}, index_file, report, "storage")
            if storage.get("driver") != "sqlite":
                report.error("DP060", index_file, "storage.driver must be sqlite.")
            storage_path = storage.get("path")
            if (
                not isinstance(storage_path, str)
                or not storage_path
                or storage_path.startswith("/")
                or "\\" in storage_path
                or any(part in ("", ".", "..") for part in storage_path.split("/"))
            ):
                report.error(
                    "DP060", index_file,
                    "storage.path must be a safe relative POSIX path.",
                )
            validate_file_entries(storage.get("views", []), "storage views", resource, index_file, report)
    if not isinstance(data_types, list):
        report.error("DP060", index_file, "dataTypes must be an array.")
        data_types = []
    if data_types and not isinstance(storage, dict):
        report.error("DP060", index_file, "A resource with dataTypes must declare storage.")
    seen_data_types = set()
    for relative in data_types:
        declaration_path = resolve_inside(resource, relative, report, index_file)
        if not declaration_path:
            continue
        declaration = read_json(declaration_path, report)
        if not isinstance(declaration, dict):
            continue
        reject_unknown(declaration, {"type", "schema", "table"}, declaration_path, report, "data type")
        data_type = declaration.get("type")
        if require_identifier(data_type, "Data type", declaration_path, report):
            if data_type in seen_data_types:
                report.error("DP008", declaration_path, f"Duplicate data type: {data_type}")
            seen_data_types.add(data_type)
        require_identifier(declaration.get("table"), "Data type table", declaration_path, report)
        schema_path = resolve_inside(resource, declaration.get("schema"), report, declaration_path)
        if schema_path:
            schema = read_json(schema_path, report)
            if not isinstance(schema, dict):
                report.error("DP060", schema_path, "Data type schema must be an object.")

    visualization_documents = {}
    for visualization_id, path in visualizations.items():
        value = read_json(path, report)
        if not isinstance(value, dict):
            continue
        reject_unknown(value, {"version", "id", "renderer", "title", "data", "spec"}, path, report, "visualization")
        if value.get("version") != 1 or value.get("id") != visualization_id:
            report.error("DP012", path, "Visualization version or id does not match its manifest entry.")
        renderer = value.get("renderer")
        if renderer not in {"vega-lite", "task-tracker"}:
            report.error("DP013", path, "Renderer must be vega-lite or task-tracker.")
        data = value.get("data")
        if not isinstance(data, dict) or data.get("source") != "graphql":
            report.error("DP014", path, "Visualization data must declare the graphql source.")
        elif data.get("queryId") not in queries:
            report.error("DP015", path, f"Unknown visualization query: {data.get('queryId')!r}")
        spec = value.get("spec")
        spec_path = resolve_inside(path.parent, spec.get("$file") if isinstance(spec, dict) else None, report, path)
        if spec_path:
            spec_value = read_json(spec_path, report)
            if renderer == "vega-lite" and isinstance(spec_value, dict) and "data" in spec_value:
                report.error(
                    "DP016", spec_path, "Vega-Lite data must be supplied by the runtime, not embedded in the spec.",
                )
        visualization_documents[visualization_id] = value

    for interface_id, path in interfaces.items():
        value = read_json(path, report)
        if not isinstance(value, dict):
            continue
        reject_unknown(value, {"root", "elements"}, path, report, "interface")
        elements = value.get("elements")
        root = value.get("root")
        if not isinstance(elements, dict) or root not in elements:
            report.error("DP020", path, "UI root must reference an element in the elements object.")
            continue
        for element_id, element in elements.items():
            if not isinstance(element, dict):
                report.error("DP021", path, f"UI element {element_id!r} must be an object.")
                continue
            reject_unknown(element, {"type", "props", "children"}, path, report, f"UI element {element_id!r}")
            component = element.get("type")
            if component not in UI_COMPONENTS:
                report.error("DP022", path, f"Unknown UI component: {component!r}")
            children = element.get("children")
            if not isinstance(children, list):
                report.error("DP023", path, f"UI element {element_id!r} children must be an array.")
            else:
                for child in children:
                    if child not in elements:
                        report.error("DP024", path, f"UI element {element_id!r} references unknown child {child!r}.")
            props = element.get("props")
            if not isinstance(props, dict):
                report.error("DP025", path, f"UI element {element_id!r} props must be an object.")
                continue
            if component == "Visualization" and props.get("visualizationId") not in visualization_documents:
                report.error("DP026", path, f"Unknown visualization: {props.get('visualizationId')!r}")
            if component == "DataTable":
                if props.get("queryId") not in queries:
                    report.error("DP027", path, f"Unknown table query: {props.get('queryId')!r}")
                if not isinstance(props.get("resultPath"), list) or not props["resultPath"]:
                    report.error("DP028", path, "DataTable resultPath must be a non-empty array.")
                if not isinstance(props.get("columns"), list) or not props["columns"]:
                    report.error("DP029", path, "DataTable columns must be a non-empty array.")

        for issue in validate_interface_action_context(value):
            report.error("DP062", path, issue.message)

    for query_id, path in queries.items():
        text = path.read_text() if path and path.is_file() else ""
        if not re.search(r"\b(query|mutation|subscription)\b", text):
            report.error("DP040", path, f"GraphQL operation {query_id!r} has no operation definition.")

    for relative in index.get("sql", []):
        path = resolve_inside(resource, relative, report, index_file)
        if path:
            if not path.is_file():
                report.error("DP001", path, "Referenced SQL file does not exist.")
            else:
                report.checked_files.add(path)

    for key in ("steampipe", "hasura"):
        if key not in index:
            continue
        path = resolve_inside(resource, index[key], report, index_file)
        if not path:
            continue
        value = read_json(path, report)
        if not isinstance(value, dict):
            continue
        if key == "steampipe":
            reject_unknown(value, {"version", "plugins"}, path, report, "Steampipe declaration")
            if value.get("version") != 1 or not isinstance(value.get("plugins"), list):
                report.error("DP050", path, "Invalid Steampipe declaration.")
            validate_env_references(value, path, report)
        else:
            reject_unknown(value, {"name", "graphql", "objects"}, path, report, "Hasura subgraph wrapper")
            if not require_identifier(value.get("name"), "Hasura subgraph name", path, report):
                continue
            graphql = value.get("graphql")
            if not isinstance(graphql, dict) or not require_identifier(graphql.get("scope"), "GraphQL scope", path, report):
                report.error("DP051", path, "Hasura subgraph must declare graphql.scope.")
            if not isinstance(value.get("objects"), list):
                report.error("DP052", path, "Hasura subgraph objects must be an array.")
    dependencies = {}
    for position, dependency in enumerate(index.get("dependencies", [])):
        if not isinstance(dependency, dict) or set(dependency) != {"alias", "resource"}:
            report.error("DP063", index_file, f"dependencies[{position}] is invalid.")
            continue
        alias = dependency.get("alias")
        target = dependency.get("resource")
        if not isinstance(alias, str) or not IDENTIFIER.fullmatch(alias):
            report.error("DP063", index_file, f"Invalid dependency alias: {alias!r}")
            continue
        if not isinstance(target, str) or not IDENTIFIER.fullmatch(target):
            report.error("DP063", index_file, f"Invalid dependency resource: {target!r}")
            continue
        if alias in dependencies:
            report.error("DP063", index_file, f"Duplicate dependency alias: {alias}")
        dependencies[alias] = target

    route_ids = set()
    def collect_route_ids(node):
        if not isinstance(node, dict):
            return
        if isinstance(node.get("id"), str):
            route_ids.add(node["id"])
        for child in node.get("children", []):
            collect_route_ids(child)
    if isinstance(routes, dict):
        collect_route_ids(routes.get("root"))

    route_exports = {}
    for position, route_export in enumerate(index.get("routeExports", [])):
        if not isinstance(route_export, dict) or set(route_export) != {"id", "route"}:
            report.error("DP063", index_file, f"routeExports[{position}] is invalid.")
            continue
        export_id = route_export.get("id")
        route_id = route_export.get("route")
        if not isinstance(export_id, str) or not IDENTIFIER.fullmatch(export_id):
            report.error("DP063", index_file, f"Invalid route export id: {export_id!r}")
            continue
        if export_id in route_exports:
            report.error("DP063", index_file, f"Duplicate route export: {export_id}")
        if route_id not in route_ids:
            report.error("DP063", index_file, f"Route export {export_id!r} references unknown route: {route_id!r}")
        route_exports[export_id] = route_id

    return {
        "id": resource_id,
        "dependencies": dependencies,
        "routeExports": route_exports,
        "routes": routes,
        "file": index_file,
    }


def validate_project(project: Path):
    project = project.resolve()
    report = Report(project)
    manifest = read_json(project / "project.json", report)
    if not isinstance(manifest, dict):
        return report
    if manifest.get("version") != 1:
        report.error("DP100", project / "project.json", "Project version must be 1.")
    reject_unknown(manifest, {"version", "id", "resources"}, project / "project.json", report, "project manifest")
    project_id = manifest.get("id")
    if not isinstance(project_id, str) or not PROJECT_IDENTIFIER.fullmatch(project_id):
        report.error("DP103", project / "project.json", f"Invalid project id: {project_id!r}")
    resources = manifest.get("resources")
    if not isinstance(resources, list) or not resources:
        report.error("DP101", project / "project.json", "Project resources must be a non-empty array.")
        return report
    resource_ids = set()
    resource_declarations = []
    for entry in resources:
        relative = entry.get("path") if isinstance(entry, dict) else None
        resource = resolve_inside(project, relative, report, project / "project.json")
        if not resource:
            continue
        declaration = validate_resource(resource, report)
        if not declaration:
            continue
        resource_id = declaration["id"]
        if resource_id in resource_ids:
            report.error("DP102", resource / "index.json", f"Duplicate resource id: {resource_id}")
        resource_ids.add(resource_id)
        resource_declarations.append(declaration)

    declarations = {item["id"]: item for item in resource_declarations}
    mount_graph = {resource_id: set() for resource_id in declarations}
    for resource_id, declaration in declarations.items():
        for alias, target in declaration["dependencies"].items():
            if target not in declarations:
                report.error(
                    "DP063", declaration["file"],
                    f"Dependency {alias!r} references unknown resource: {target!r}",
                )

        def visit_mounts(node):
            if not isinstance(node, dict):
                return
            mount = node.get("mount")
            if isinstance(mount, dict) and isinstance(mount.get("dependency"), str):
                alias = mount["dependency"]
                target = declaration["dependencies"].get(alias)
                if target is None:
                    report.error(
                        "DP063", declaration["file"],
                        f"Mount {node.get('id')!r} references unknown dependency: {alias!r}",
                    )
                elif target in declarations:
                    mount_graph[resource_id].add(target)
            for child in node.get("children", []):
                visit_mounts(child)
        routes = declaration["routes"]
        if isinstance(routes, dict):
            visit_mounts(routes.get("root"))

    visiting = set()
    visited = set()
    def check_mount_cycle(resource_id, path):
        if resource_id in visiting:
            report.error(
                "DP063", declarations[resource_id]["file"],
                f"Resource mount cycle detected: {' -> '.join([*path, resource_id])}",
            )
            return
        if resource_id in visited:
            return
        visiting.add(resource_id)
        for target in sorted(mount_graph[resource_id]):
            check_mount_cycle(target, [*path, resource_id])
        visiting.remove(resource_id)
        visited.add(resource_id)

    for resource_id in sorted(declarations):
        check_mount_cycle(resource_id, [])
    return report
