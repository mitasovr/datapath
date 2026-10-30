"""Dependency-free semantic validation for Datapath project declarations."""

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re


IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
PROJECT_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
UI_COMPONENTS = {
    "TwoColumnLayout", "Sidebar", "Navigation", "NavigationGroup",
    "NavigationItem", "Main", "Card", "Visualization", "DataTable", "TodoList",
    "Form", "TextInput", "FileInput", "HiddenInput", "SubmitButton", "TodoSummary", "TodoItems",
    "EmptyState",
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


def validate_resource(resource: Path, report: Report):
    index_file = resource / "index.json"
    index = read_json(index_file, report)
    if not isinstance(index, dict):
        return None
    if index.get("version") != 1:
        report.error("DP010", index_file, "Resource version must be 1.")
    reject_unknown(
        index,
        {"version", "id", "entrypoint", "interfaces", "queries", "schemas", "storage", "dataTypes", "visualizations", "steampipe", "sql", "hasura"},
        index_file,
        report,
        "resource manifest",
    )
    resource_id = index.get("id")
    require_identifier(resource_id, "Resource id", index_file, report)

    interfaces = validate_file_entries(index.get("interfaces"), "interfaces", resource, index_file, report)
    queries = validate_file_entries(index.get("queries"), "queries", resource, index_file, report)
    schemas = validate_file_entries(index.get("schemas", []), "schemas", resource, index_file, report)
    visualizations = validate_file_entries(index.get("visualizations"), "visualizations", resource, index_file, report)
    entrypoint = index.get("entrypoint")
    entrypoint_id = entrypoint.get("interface") if isinstance(entrypoint, dict) else None
    if entrypoint_id not in interfaces:
        report.error("DP011", index_file, f"Unknown entrypoint interface: {entrypoint_id!r}")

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
    return resource_id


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
    for entry in resources:
        relative = entry.get("path") if isinstance(entry, dict) else None
        resource = resolve_inside(project, relative, report, project / "project.json")
        if not resource:
            continue
        resource_id = validate_resource(resource, report)
        if resource_id in resource_ids:
            report.error("DP102", resource / "index.json", f"Duplicate resource id: {resource_id}")
        resource_ids.add(resource_id)
    return report
