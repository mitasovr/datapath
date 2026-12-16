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

from contracts.worker_ui import load_ui


IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
PROJECT_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
RESOURCE_PREFIX = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._~-]*(?:/[A-Za-z0-9][A-Za-z0-9._~-]*)*$"
)
RESERVED_RESOURCE_PREFIXES = {"api", "graphql", "runtime"}
ROUTE_PATH = re.compile(
    r"^(?!(?:.*/)?\.{1,2}(?:/|$))(?:[A-Za-z0-9._-]+|:[A-Za-z][A-Za-z0-9_]*)(?:/(?:[A-Za-z0-9._-]+|:[A-Za-z][A-Za-z0-9_]*))*$"
)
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


def validate_route_tree(value, path, report):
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

    def validate_search_scalar(name, declaration, route_id, *, allow_default=True):
        if not isinstance(declaration, dict):
            report.error("DP061", path, f"Search parameter {name!r} on route {route_id!r} must be an object.")
            return
        kind = declaration.get("type")
        allowed = {
            "string": {"type", "allowEmpty", "default"},
            "enum": {"type", "values", "default"},
            "integer": {"type", "minimum", "maximum", "default"},
            "number": {"type", "minimum", "maximum", "default"},
            "boolean": {"type", "default"},
        }.get(kind)
        if allowed is None:
            report.error("DP061", path, f"Search parameter {name!r} has unsupported type: {kind!r}")
            return
        if not allow_default:
            allowed = allowed - {"default"}
        for key in sorted(set(declaration) - allowed):
            report.error("DP061", path, f"Unknown field {key!r} in search parameter {name!r}.")

        default = declaration.get("default")
        if kind == "string":
            if "allowEmpty" in declaration and not isinstance(declaration["allowEmpty"], bool):
                report.error("DP061", path, f"Search parameter {name!r} allowEmpty must be boolean.")
            if default is not None and not isinstance(default, str):
                report.error("DP061", path, f"Search parameter {name!r} default must be a string.")
            if default == "" and declaration.get("allowEmpty") is False:
                report.error("DP061", path, f"Search parameter {name!r} default cannot be empty.")
        elif kind == "enum":
            values = declaration.get("values")
            if not isinstance(values, list) or not values or not all(isinstance(item, str) for item in values):
                report.error("DP061", path, f"Search parameter {name!r} values must be a non-empty string array.")
            elif len(set(values)) != len(values):
                report.error("DP061", path, f"Search parameter {name!r} values must be unique.")
            elif default is not None and default not in values:
                report.error("DP061", path, f"Search parameter {name!r} default must be one of values.")
        elif kind in {"integer", "number"}:
            numeric = lambda item: isinstance(item, (int, float)) and not isinstance(item, bool)
            for field in ("minimum", "maximum"):
                if field in declaration and not numeric(declaration[field]):
                    report.error("DP061", path, f"Search parameter {name!r} {field} must be numeric.")
            if default is not None and (not numeric(default) or (kind == "integer" and not isinstance(default, int))):
                report.error("DP061", path, f"Search parameter {name!r} has an invalid default.")
            minimum = declaration.get("minimum")
            maximum = declaration.get("maximum")
            if numeric(minimum) and numeric(maximum) and minimum > maximum:
                report.error("DP061", path, f"Search parameter {name!r} minimum cannot exceed maximum.")
            if numeric(default) and (
                (numeric(minimum) and default < minimum) or (numeric(maximum) and default > maximum)
            ):
                report.error("DP061", path, f"Search parameter {name!r} default is outside the allowed range.")
        elif kind == "boolean" and default is not None and not isinstance(default, bool):
            report.error("DP061", path, f"Search parameter {name!r} default must be boolean.")

    def validate_search(search, route_id, inherited_search):
        effective = set(inherited_search)
        if search is None:
            return effective
        if not isinstance(search, dict):
            report.error("DP061", path, f"Route {route_id!r} search must be an object.")
            return effective
        for name, declaration in search.items():
            if not isinstance(name, str) or not IDENTIFIER.fullmatch(name):
                report.error("DP061", path, f"Invalid search parameter name: {name!r}")
                continue
            if name in effective:
                report.error("DP061", path, f"Route {route_id!r} redeclares search parameter {name!r} from an ancestor.")
            effective.add(name)
            if isinstance(declaration, dict) and declaration.get("type") == "array":
                for key in sorted(set(declaration) - {"type", "items", "default"}):
                    report.error("DP061", path, f"Unknown field {key!r} in search parameter {name!r}.")
                validate_search_scalar(name, declaration.get("items"), route_id, allow_default=False)
                if "default" in declaration:
                    if not isinstance(declaration["default"], list):
                        report.error("DP061", path, f"Search parameter {name!r} default must be an array.")
                    elif any(
                        not search_scalar_accepts(declaration.get("items"), item)
                        for item in declaration["default"]
                    ):
                        report.error(
                            "DP061", path,
                            f"Search parameter {name!r} array default contains an invalid item.",
                        )
            else:
                validate_search_scalar(name, declaration, route_id)
        return effective

    def visit(node, inherited_search=None):
        inherited_search = inherited_search or set()
        if not isinstance(node, dict):
            report.error("DP061", path, "Route node must be an object.")
            return
        for key in sorted(set(node) - {"id", "path", "index", "search", "children"}):
            report.error("DP061", path, f"Unknown route field: {key}")

        route_id = node.get("id")
        if not isinstance(route_id, str) or not IDENTIFIER.fullmatch(route_id):
            report.error("DP061", path, f"Invalid route id: {route_id!r}")
        elif route_id in route_ids:
            report.error("DP061", path, f"Duplicate route id: {route_id}")
        else:
            route_ids.add(route_id)

        effective_search = validate_search(node.get("search"), route_id, inherited_search)

        route_path = node.get("path")
        if route_path is not None and (
            not isinstance(route_path, str) or not ROUTE_PATH.fullmatch(route_path)
        ):
            report.error("DP061", path, f"Route {route_id!r} must use a valid relative path.")

        index = node.get("index")
        if index is not None and index is not True:
            report.error("DP061", path, f"Route {route_id!r} index must be true.")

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
            visit(child, effective_search)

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
        {"version", "id", "ui", "queries", "routing", "schemas",
         "storage", "dataTypes", "steampipe", "sql", "hasura", "eventSource", "triggers"},
        index_file,
        report,
        "resource manifest",
    )
    resource_id = index.get("id")
    require_identifier(resource_id, "Resource id", index_file, report)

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
                validate_route_tree(routes, routing_path, report)

    for schema_id, path in schemas.items():
        value = read_json(path, report)
        if not isinstance(value, dict):
            report.error("DP060", path, f"JSON Schema {schema_id!r} must be an object.")

    storage = index.get("storage")
    data_types = index.get("dataTypes", [])
    if "storage" in index:
        if not isinstance(storage, dict):
            report.error("DP060", index_file, "storage must be an object.")
        else:
            reject_unknown(storage, {"driver", "path", "attachments"}, index_file, report, "storage")
            attachments = storage.get("attachments", [])
            if not isinstance(attachments, list):
                report.error("DP060", index_file, "storage.attachments must be an array.")
            else:
                seen = {"main", "temp"}
                if isinstance(resource_id, str):
                    seen.add(resource_id)
                for name in attachments:
                    if not isinstance(name, str) or name in seen:
                        report.error("DP060", index_file, f"Invalid or duplicate SQLite attachment: {name!r}.")
                    else:
                        require_identifier(name, "SQLite attachment", index_file, report)
                        seen.add(name)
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
            dbt_project = resolve_inside(resource, "dbt/dbt_project.yml", report, index_file)
            if dbt_project and not dbt_project.is_file():
                report.error("DP060", index_file, "SQLite storage requires dbt/dbt_project.yml.")
    if "eventSource" in index:
        require_identifier(index["eventSource"], "Event source view", index_file, report)
    if ("eventSource" in index or "triggers" in index) and not isinstance(storage, dict):
        report.error("DP060", index_file, "Event declarations require SQLite storage.")
    triggers = index.get("triggers", [])
    if not isinstance(triggers, list) or len(triggers) > 1:
        report.error("DP060", index_file, "triggers must contain at most one file.ready trigger.")
    else:
        for trigger in triggers:
            if not isinstance(trigger, dict):
                report.error("DP060", index_file, "A dbt trigger must be an object.")
                continue
            reject_unknown(trigger, {"event", "action", "attributes"}, index_file, report, "trigger")
            attributes = trigger.get("attributes")
            if (trigger.get("event") != "file.ready" or trigger.get("action") != "dbt"
                    or not isinstance(attributes, dict) or set(attributes) != {"select"}
                    or not isinstance(attributes["select"], str) or not attributes["select"].strip()):
                report.error("DP060", index_file, "A file.ready trigger requires action dbt and a selector.")
    if not isinstance(data_types, list):
        report.error("DP060", index_file, "dataTypes must be an array.")
        data_types = []
    if data_types and not isinstance(storage, dict):
        report.error("DP060", index_file, "A resource with dataTypes must declare storage.")
    seen_data_types = set()
    for declaration in data_types:
        if not isinstance(declaration, dict):
            report.error("DP060", index_file, "Each data type must be an inline object.")
            continue
        reject_unknown(
            declaration,
            {"type", "schema", "table", "writeCheck"},
            index_file,
            report,
            "data type",
        )
        data_type = declaration.get("type")
        if require_identifier(data_type, "Data type", index_file, report):
            if data_type in seen_data_types:
                report.error("DP008", index_file, f"Duplicate data type: {data_type}")
            seen_data_types.add(data_type)
        require_identifier(declaration.get("table"), "Data type table", index_file, report)
        if "writeCheck" in declaration:
            require_identifier(declaration["writeCheck"], "writeCheck", index_file, report)
        schema_path = resolve_inside(resource, declaration.get("schema"), report, index_file)
        if schema_path:
            schema = read_json(schema_path, report)
            if not isinstance(schema, dict):
                report.error("DP060", schema_path, "Data type schema must be an object.")
    try:
        load_ui(resource, index.get("ui"), report.checked_files)
    except (ValueError, OSError) as exc:
        report.error("DP020", index_file, str(exc))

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
    return {
        "id": resource_id,
        "routes": routes,
        "file": index_file,
        "storage": storage if isinstance(storage, dict) else {},
    }


def validate_project(project: Path):
    project = project.resolve()
    report = Report(project)
    manifest = read_json(project / "project.json", report)
    if not isinstance(manifest, dict):
        return report
    if manifest.get("version") != 1:
        report.error("DP100", project / "project.json", "Project version must be 1.")
    reject_unknown(
        manifest,
        {"version", "id", "defaultResource", "resources", "data"},
        project / "project.json",
        report,
        "project manifest",
    )
    project_id = manifest.get("id")
    if not isinstance(project_id, str) or not PROJECT_IDENTIFIER.fullmatch(project_id):
        report.error("DP103", project / "project.json", f"Invalid project id: {project_id!r}")
    project_data = manifest.get("data")
    if project_data is not None:
        if not isinstance(project_data, dict):
            report.error("DP106", project / "project.json", "Project data must be an object.")
        else:
            reject_unknown(
                project_data, {"path"}, project / "project.json", report, "project data",
            )
            if not isinstance(project_data.get("path"), str) or not project_data["path"]:
                report.error(
                    "DP106", project / "project.json",
                    "Project data path must be a non-empty string.",
                )
    resources = manifest.get("resources")
    if not isinstance(resources, list) or not resources:
        report.error("DP101", project / "project.json", "Project resources must be a non-empty array.")
        return report
    resource_ids = set()
    resource_prefixes = set()
    resource_declarations = []
    for position, entry in enumerate(resources):
        if not isinstance(entry, dict):
            report.error(
                "DP104", project / "project.json",
                f"Project resource at position {position} must be an object.",
            )
            continue
        reject_unknown(
            entry, {"path", "prefix", "data", "workerQueryFields"}, project / "project.json", report,
            f"project resource at position {position}",
        )
        fields = entry.get("workerQueryFields", [])
        if (not isinstance(fields, list)
                or any(not isinstance(field, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", field) for field in fields)
                or len(fields) != len(set(fields))):
            report.error("DP104", project / "project.json", "workerQueryFields must list unique GraphQL field names.")
        resource_data = entry.get("data")
        if resource_data is not None:
            if not isinstance(resource_data, dict):
                report.error(
                    "DP106", project / "project.json",
                    f"Resource data at position {position} must be an object.",
                )
            else:
                reject_unknown(
                    resource_data, {"path"}, project / "project.json", report,
                    f"resource data at position {position}",
                )
                if not isinstance(resource_data.get("path"), str) or not resource_data["path"]:
                    report.error(
                        "DP106", project / "project.json",
                        f"Resource data path at position {position} must be a non-empty string.",
                    )
        prefix = entry.get("prefix")
        if not isinstance(prefix, str) or not RESOURCE_PREFIX.fullmatch(prefix):
            report.error(
                "DP104", project / "project.json",
                f"Invalid resource prefix at position {position}: {prefix!r}",
            )
        elif prefix.split("/", 1)[0] in RESERVED_RESOURCE_PREFIXES:
            report.error(
                "DP104", project / "project.json",
                f"Reserved resource prefix: {prefix}",
            )
        elif prefix in resource_prefixes:
            report.error(
                "DP104", project / "project.json",
                f"Duplicate resource prefix: {prefix}",
            )
        elif any(
            prefix.startswith(f"{existing}/")
            or existing.startswith(f"{prefix}/")
            for existing in resource_prefixes
        ):
            report.error(
                "DP104", project / "project.json",
                f"Overlapping resource prefixes: {prefix}",
            )
        else:
            resource_prefixes.add(prefix)
        reference = entry.get("path")
        if not isinstance(reference, str) or not reference:
            report.error("DP003", project / "project.json", "File reference must be a non-empty string.")
            continue
        resource = (project / reference).resolve()
        declaration = validate_resource(resource, report)
        if not declaration:
            continue
        resource_id = declaration["id"]
        if resource_id in resource_ids:
            report.error("DP102", resource / "index.json", f"Duplicate resource id: {resource_id}")
        resource_ids.add(resource_id)
        resource_declarations.append(declaration)

    sqlite_resources = {item["id"] for item in resource_declarations
                        if isinstance(item["id"], str) and item["storage"].get("driver") == "sqlite"}
    for item in resource_declarations:
        attachments = item["storage"].get("attachments", [])
        if isinstance(attachments, list):
            for name in attachments:
                if isinstance(name, str) and name not in sqlite_resources:
                    report.error("DP060", item["file"], f"Unknown SQLite resource attachment: {name!r}.")

    default_resource = manifest.get("defaultResource")
    if not isinstance(default_resource, str) or not IDENTIFIER.fullmatch(default_resource):
        report.error(
            "DP105", project / "project.json",
            f"Project defaultResource must be a resource id: {default_resource!r}",
        )
    elif default_resource not in resource_ids:
        report.error(
            "DP105", project / "project.json",
            f"Project defaultResource references unknown resource: {default_resource!r}",
        )

    return report
