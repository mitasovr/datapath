"""Dependency-free semantic validation for Datapath resource declarations."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import sys


RUNTIME = Path(__file__).resolve().parents[1]
if str(RUNTIME) not in sys.path:
    sys.path.insert(0, str(RUNTIME))

from contracts.worker_ui import load_ui
from contracts.configured_catalog import unique
from contracts.resource_graph import application_packages
from contracts.resource_manifest import RESOURCE_FIELDS, validate_package
from contracts.slots import ApplicationSlots
from contracts.rest import rest_bindings
from contracts.connections import bindings, duckdb_storage, declaration as read_declaration


IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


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


def read_json(path: Path, report: Report, *, unique_keys=False):
    report.checked_files.add(path)
    if not path.is_file():
        report.error("DP001", path, "Referenced file does not exist.")
        return None
    try:
        return json.loads(path.read_text(), object_pairs_hook=unique if unique_keys else None)
    except json.JSONDecodeError as error:
        report.error(
            "DP002", path,
            f"Invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}",
            "Fix the JSON syntax and run validate again.",
        )
        return None
    except ValueError as error:
        report.error("DP002", path, str(error))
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


def validate_resource(resource: Path, report: Report):
    index_file = resource / "index.json"
    previous = len(report.diagnostics)
    index = read_json(index_file, report, unique_keys=True)
    if not isinstance(index, dict):
        if len(report.diagnostics) == previous:
            report.error("DP010", index_file, "Resource manifest must be an object.")
        return None
    reject_unknown(index, RESOURCE_FIELDS, index_file, report, "resource manifest")
    try:
        # load_ui reports declaration and asset errors together under DP020.
        validate_package(index, check_ui=False)
    except ValueError as exc:
        report.error("DP010", index_file, str(exc))
    resource_id = index.get("id")
    require_identifier(resource_id, "Resource id", index_file, report)

    entries = index.get("queries", [])
    queries = validate_file_entries(entries, "queries", resource, index_file, report)
    for position, entry in enumerate(entries if isinstance(entries, list) else []):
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
    for schema_id, path in schemas.items():
        value = read_json(path, report)
        if not isinstance(value, dict):
            report.error("DP060", path, f"JSON Schema {schema_id!r} must be an object.")

    try:
        bindings(resource, index, report.checked_files)
        rest = rest_bindings(resource, index, report.checked_files)
        if duckdb_storage(index):
            if "dataTypes" in index or rest:
                read_declaration(resource, "dbt/dbt_project.yml", report.checked_files)
    except (ValueError, OSError) as exc:
        report.error("DP065", index_file, str(exc))

    storage = index.get("storage")
    data_types = index.get("dataTypes", [])
    if "storage" in index and not (isinstance(storage, dict) and storage.get("driver") == "duckdb"):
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
                report.error("DP060", index_file, "storage.driver must be sqlite or duckdb.")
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
    if "ui" in index:
        try:
            load_ui(resource, index.get("ui"), report.checked_files)
        except (ValueError, OSError) as exc:
            report.error("DP020", index_file, str(exc))

    for query_id, path in queries.items():
        text = path.read_text() if path and path.is_file() else ""
        if not re.search(r"\b(query|mutation|subscription)\b", text):
            report.error("DP040", path, f"GraphQL operation {query_id!r} has no operation definition.")

    if "hasura" in index:
        path = resolve_inside(resource, index["hasura"], report, index_file)
        value = read_json(path, report) if path else None
        if isinstance(value, dict):
            reject_unknown(value, {"name", "graphql", "objects"}, path, report, "Hasura subgraph wrapper")
            require_identifier(value.get("name"), "Hasura subgraph name", path, report)
            graphql = value.get("graphql")
            if not isinstance(graphql, dict) or not require_identifier(graphql.get("scope"), "GraphQL scope", path, report):
                report.error("DP051", path, "Hasura subgraph must declare graphql.scope.")
            if not isinstance(value.get("objects"), list):
                report.error("DP052", path, "Hasura subgraph objects must be an array.")
    return {
        "id": resource_id,
        "version": index.get("version"),
        "dependencies": index.get("dependencies", {}),
        "file": index_file,
        "storage": storage if isinstance(storage, dict) else {},
    }


def validate_application(resource: Path, store: Path):
    """Validate all packages selected by the root and its recursive exact pins."""
    resource = resource.resolve()
    report = Report(resource)
    try:
        entries = application_packages(resource, store)
        for directory, index in entries:
            validate_resource(directory, report)
        root = entries[-1][1]["id"]
        if not report.errors:
            directories = {index["id"]: directory for directory, index in entries}
            slots = ApplicationSlots(root, {index["id"]: index for _, index in entries})
            for warning in slots.warnings():
                file = directories[warning["resource"]] / "index.json"
                report.add("warning", warning["code"], file, warning["message"])
        return report, root
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        report.error("DP107", resource / "index.json", str(exc))
        return report, None
