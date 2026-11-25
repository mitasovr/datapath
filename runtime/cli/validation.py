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
RESOURCE_PREFIX = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._~-]*(?:/[A-Za-z0-9][A-Za-z0-9._~-]*)*$"
)
RESERVED_RESOURCE_PREFIXES = {"api", "graphql", "runtime"}
ROUTE_PATH = re.compile(
    r"^(?!(?:.*/)?\.{1,2}(?:/|$))(?:[A-Za-z0-9._-]+|:[A-Za-z][A-Za-z0-9_]*)(?:/(?:[A-Za-z0-9._-]+|:[A-Za-z][A-Za-z0-9_]*))*$"
)
UI_COMPONENTS = {
    "TwoColumnLayout", "Sidebar", "Navigation", "NavigationGroup",
    "NavigationItem", "Main", "Card", "Vega", "VegaLite", "TaskTracker", "DataTable", "TableBrowser", "UploadQueue", "TodoList", "Query", "Text", "ForEach",
    "Table", "TableHead", "TableBody", "TableRow", "TableHeader", "TableCell", "ActionButton", "Toolbar", "ActionGroup",
    "Details", "SelectInput", "MatchPreview",
    "ActiveFilters", "PageFilter", "PageDateRangeFilter",
    "Form", "FieldGroup", "TextInput", "FileInput", "HiddenInput", "UUIDInput", "SubmitButton", "TodoSummary", "TodoItems",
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


def validate_parameter_bindings(value, path, report, label):
    if not isinstance(value, dict):
        return
    variables = value.get("variables")
    bindings = value.get("parameterBindings")
    if bindings is None:
        return
    if not isinstance(bindings, dict) or any(
        not isinstance(name, str) or not name
        or not isinstance(parameter, str) or not parameter
        for name, parameter in bindings.items()
    ):
        report.error(
            "DP063", path,
            f"{label} parameterBindings must map non-empty GraphQL variable names to non-empty page parameter names.",
        )
        return
    if isinstance(variables, dict):
        for name in sorted(set(variables) & set(bindings)):
            report.error(
                "DP063", path,
                f"{label} GraphQL variable {name!r} cannot be declared in both variables and parameterBindings.",
            )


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
        for key in sorted(set(node) - {"id", "path", "index", "interface", "search", "children"}):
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

        interface_id = node.get("interface")
        if interface_id is not None and interface_id not in interfaces:
            report.error(
                "DP061", path,
                f"Route {route_id!r} references unknown interface: {interface_id!r}",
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
            visit(child, effective_search)

    visit(root)


def validate_vega_spec(renderer, spec_path, report):
    spec_value = read_json(spec_path, report)
    if not isinstance(spec_value, dict):
        if spec_value is not None:
            report.error("DP016", spec_path, "Chart spec must be an object.")
        return
    if renderer == "vega-lite" and "data" in spec_value:
        report.error(
            "DP016", spec_path, "Vega-Lite data must be supplied by the runtime, not embedded in the spec.",
        )
    if renderer == "vega":
        datasets = spec_value.get("data")
        sources = [
            dataset for dataset in datasets
            if isinstance(dataset, dict) and dataset.get("name") == "source"
        ] if isinstance(datasets, list) else []
        if len(sources) != 1 or any(key in sources[0] for key in ("values", "url", "source")):
            report.error(
                "DP016", spec_path,
                "Vega requires one dataset named source with no values, url, or source.",
            )


def validate_resource(resource: Path, report: Report):
    index_file = resource / "index.json"
    index = read_json(index_file, report)
    if not isinstance(index, dict):
        return None
    if index.get("version") != 1:
        report.error("DP010", index_file, "Resource version must be 1.")
    reject_unknown(
        index,
        {"version", "id", "entrypoint", "interfaces", "queries", "routing", "schemas", "storage", "dataTypes", "extractionFormats", "sourceFormats", "stableContracts", "contractAssertions", "contractMappings", "steampipe", "sql", "hasura"},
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
    validate_file_entries(
        index.get("contractAssertions", []),
        "contractAssertions",
        resource,
        index_file,
        report,
    )
    contract_mappings = validate_file_entries(
        index.get("contractMappings", []),
        "contractMappings",
        resource,
        index_file,
        report,
    )
    for mapping_id, mapping_path in contract_mappings.items():
        declaration = read_json(mapping_path, report)
        required = {
            "id", "version", "status", "sourceFormat", "targetContract", "view",
            "confidence", "fields", "assumptions", "diagnostics",
        }
        if (
            not isinstance(declaration, dict)
            or not required <= set(declaration) <= required | {"reconciliationAnchor"}
            or declaration.get("reconciliationAnchor", "transaction_type") != "transaction_type"
        ):
            report.error("DP060", mapping_path, "Contract mapping has invalid fields.")
            continue
        if declaration.get("id") != mapping_id or not declaration.get("version"):
            report.error("DP060", mapping_path, "Contract mapping identity is invalid.")
        if declaration.get("status") not in {"proposal", "needs_confirmation", "active"}:
            report.error("DP060", mapping_path, "Contract mapping status is invalid.")
        confidence = declaration.get("confidence")
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0 <= confidence <= 1
        ):
            report.error("DP060", mapping_path, "Contract mapping confidence must be between 0 and 1.")
        for identity_name in ("sourceFormat", "targetContract"):
            identity = declaration.get(identity_name)
            if (
                not isinstance(identity, dict)
                or set(identity) != {"id", "version"}
                or not isinstance(identity.get("id"), str)
                or not identity["id"]
                or not isinstance(identity.get("version"), str)
                or not identity["version"]
            ):
                report.error("DP060", mapping_path, f"Contract mapping {identity_name} is invalid.")
        require_identifier(declaration.get("view"), "Contract mapping view", mapping_path, report)
        fields = declaration.get("fields")
        targets = set()
        if not isinstance(fields, list) or not fields:
            report.error("DP060", mapping_path, "Contract mapping fields must be a non-empty array.")
        else:
            for position, field in enumerate(fields):
                if (
                    not isinstance(field, dict)
                    or set(field) != {"target", "sources", "expression", "conversion"}
                    or not isinstance(field.get("target"), str)
                    or not field["target"]
                    or field["target"] in targets
                    or not isinstance(field.get("sources"), list)
                    or not all(isinstance(value, str) and value for value in field["sources"])
                    or not isinstance(field.get("expression"), str)
                    or not field["expression"]
                    or not isinstance(field.get("conversion"), str)
                    or not field["conversion"]
                ):
                    report.error("DP060", mapping_path, f"Contract mapping field {position} is invalid.")
                    continue
                targets.add(field["target"])
        assumptions = declaration.get("assumptions")
        if not isinstance(assumptions, list) or not all(
            isinstance(value, str) and value for value in assumptions
        ):
            report.error("DP060", mapping_path, "Contract mapping assumptions are invalid.")
        if not isinstance(declaration.get("diagnostics"), list):
            report.error("DP060", mapping_path, "Contract mapping diagnostics must be an array.")
    extraction_formats = index.get("extractionFormats", [])
    if not isinstance(extraction_formats, list):
        report.error("DP060", index_file, "extractionFormats must be an array.")
        extraction_formats = []
    seen_extraction_formats = set()
    for position, entry in enumerate(extraction_formats):
        if not isinstance(entry, dict):
            report.error("DP060", index_file, f"extractionFormats[{position}] must be an object.")
            continue
        reject_unknown(
            entry, {"id", "file", "schema", "metadata", "fixtures"}, index_file, report,
            f"extractionFormats[{position}]",
        )
        format_id = entry.get("id")
        if require_identifier(format_id, "Extraction format id", index_file, report):
            if format_id in seen_extraction_formats:
                report.error("DP008", index_file, f"Duplicate extraction format: {format_id}")
            seen_extraction_formats.add(format_id)
        resolve_inside(resource, entry.get("file"), report, index_file)
        schema_path = resolve_inside(resource, entry.get("schema"), report, index_file)
        if schema_path:
            schema = read_json(schema_path, report)
            if not isinstance(schema, dict):
                report.error("DP060", schema_path, "Extraction output schema must be an object.")
        metadata_path = (
            resolve_inside(resource, entry.get("metadata"), report, index_file)
            if "metadata" in entry
            else None
        )
        if metadata_path and not isinstance(read_json(metadata_path, report), dict):
            report.error("DP060", metadata_path, "Extraction metadata must be an object.")
        fixtures = entry.get("fixtures", [])
        if not isinstance(fixtures, list):
            report.error("DP060", index_file, f"extractionFormats[{position}].fixtures must be an array.")
            fixtures = []
        seen_fixtures = set()
        for fixture_position, fixture in enumerate(fixtures):
            label = f"extractionFormats[{position}].fixtures[{fixture_position}]"
            if not isinstance(fixture, dict):
                report.error("DP060", index_file, f"{label} must be an object.")
                continue
            reject_unknown(fixture, {"id", "input", "expected"}, index_file, report, label)
            fixture_id = fixture.get("id")
            if require_identifier(fixture_id, "Extraction fixture id", index_file, report):
                if fixture_id in seen_fixtures:
                    report.error("DP008", index_file, f"Duplicate extraction fixture: {fixture_id}")
                seen_fixtures.add(fixture_id)
            for key in ("input", "expected"):
                fixture_path = resolve_inside(resource, fixture.get(key), report, index_file)
                if fixture_path:
                    read_json(fixture_path, report)
    source_formats = index.get("sourceFormats", [])
    if not isinstance(source_formats, list):
        report.error("DP060", index_file, "sourceFormats must be an array.")
        source_formats = []
    seen_source_formats = set()
    for position, entry in enumerate(source_formats):
        if not isinstance(entry, dict):
            report.error("DP060", index_file, f"sourceFormats[{position}] must be an object.")
            continue
        reject_unknown(entry, {"id", "file"}, index_file, report, f"sourceFormats[{position}]")
        format_id = entry.get("id")
        if require_identifier(format_id, "Source format id", index_file, report):
            if format_id in seen_source_formats:
                report.error("DP008", index_file, f"Duplicate source format: {format_id}")
            seen_source_formats.add(format_id)
        format_path = resolve_inside(resource, entry.get("file"), report, index_file)
        if format_path:
            declaration = read_json(format_path, report)
            if not isinstance(declaration, dict):
                report.error("DP060", format_path, "Source format declaration must be an object.")
    stable_contracts = index.get("stableContracts", [])
    if not isinstance(stable_contracts, list):
        report.error("DP060", index_file, "stableContracts must be an array.")
        stable_contracts = []
    seen_contracts = set()
    for position, entry in enumerate(stable_contracts):
        if not isinstance(entry, dict):
            report.error("DP060", index_file, f"stableContracts[{position}] must be an object.")
            continue
        reject_unknown(
            entry, {"id", "version", "schema"}, index_file, report,
            f"stableContracts[{position}]",
        )
        contract_id = entry.get("id")
        contract_version = entry.get("version")
        if require_identifier(contract_id, "Stable contract id", index_file, report):
            identity = (contract_id, contract_version)
            if identity in seen_contracts:
                report.error("DP008", index_file, f"Duplicate stable contract: {identity}")
            seen_contracts.add(identity)
        if not isinstance(contract_version, str) or not contract_version:
            report.error("DP060", index_file, f"stableContracts[{position}].version is required.")
        schema_path = resolve_inside(resource, entry.get("schema"), report, index_file)
        if schema_path and not isinstance(read_json(schema_path, report), dict):
            report.error("DP060", schema_path, "Stable contract schema must be an object.")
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
    view_entries = storage.get("views", []) if isinstance(storage, dict) else []
    storage_view_ids = [
        view.get("id") for view in view_entries if isinstance(view, dict)
    ] if isinstance(view_entries, list) else []
    for view in view_entries if isinstance(view_entries, list) else []:
        if not isinstance(view, dict) or "jsonArrayColumns" not in view:
            continue
        json_arrays = view["jsonArrayColumns"]
        if not isinstance(json_arrays, (list, dict)):
            report.error("DP060", index_file, "Storage view jsonArrayColumns must be an array or object.")
            continue
        valid = [require_identifier(column, "JSON array column", index_file, report) for column in json_arrays]
        if all(valid) and len(set(json_arrays)) != len(json_arrays):
            report.error("DP060", index_file, "Duplicate JSON array columns in storage view.")
        if isinstance(json_arrays, dict) and any(value not in ("json", "text") for value in json_arrays.values()):
            report.error("DP060", index_file, "JSON array element types must be json or text.")
    seen_data_types = set()
    source_instance_bindings = []
    for relative in data_types:
        declaration_path = resolve_inside(resource, relative, report, index_file)
        if not declaration_path:
            continue
        declaration = read_json(declaration_path, report)
        if not isinstance(declaration, dict):
            continue
        reject_unknown(
            declaration,
            {"type", "schema", "table", "sourceInstance", "writeCheck"},
            declaration_path,
            report,
            "data type",
        )
        data_type = declaration.get("type")
        if require_identifier(data_type, "Data type", declaration_path, report):
            if data_type in seen_data_types:
                report.error("DP008", declaration_path, f"Duplicate data type: {data_type}")
            seen_data_types.add(data_type)
        require_identifier(declaration.get("table"), "Data type table", declaration_path, report)
        if "writeCheck" in declaration:
            check = declaration["writeCheck"]
            if not isinstance(check, str) or check not in storage_view_ids:
                report.error(
                    "DP060", declaration_path, "writeCheck must name a declared storage view."
                )
        binding = declaration.get("sourceInstance")
        if binding is not None:
            if not isinstance(binding, dict):
                report.error("DP060", declaration_path, "sourceInstance must be an object.")
            else:
                reject_unknown(
                    binding,
                    {"type", "idField", "snapshotFields"},
                    declaration_path,
                    report,
                    "sourceInstance",
                )
                source_type = binding.get("type")
                require_identifier(source_type, "Source instance type", declaration_path, report)
                require_identifier(
                    binding.get("idField"),
                    "Source instance id field",
                    declaration_path,
                    report,
                )
                snapshot_fields = binding.get("snapshotFields")
                if not isinstance(snapshot_fields, dict) or not snapshot_fields:
                    report.error(
                        "DP060",
                        declaration_path,
                        "sourceInstance.snapshotFields must be a non-empty object.",
                    )
                else:
                    for target, source in snapshot_fields.items():
                        require_identifier(
                            target, "Source instance snapshot target", declaration_path, report
                        )
                        require_identifier(
                            source, "Source instance snapshot source", declaration_path, report
                        )
                source_instance_bindings.append((declaration_path, source_type))
        schema_path = resolve_inside(resource, declaration.get("schema"), report, declaration_path)
        if schema_path:
            schema = read_json(schema_path, report)
            if not isinstance(schema, dict):
                report.error("DP060", schema_path, "Data type schema must be an object.")
    for declaration_path, source_type in source_instance_bindings:
        if source_type not in seen_data_types:
            report.error(
                "DP060",
                declaration_path,
                f"sourceInstance refers to unknown data type: {source_type}",
            )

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
            if component in {"Vega", "VegaLite", "TaskTracker"}:
                data = props.get("data")
                if not isinstance(data, dict) or data.get("source") != "graphql":
                    report.error("DP014", path, f"{component} data must declare the graphql source.")
                else:
                    validate_parameter_bindings(data, path, report, component)
                    if data.get("queryId") not in queries:
                        report.error("DP015", path, f"Unknown chart query: {data.get('queryId')!r}")
                    if not data.get("endpoint") or not isinstance(data.get("resultPath"), list) or not data["resultPath"]:
                        report.error("DP016", path, f"{component} data requires an endpoint and resultPath.")
                spec = props.get("spec")
                reference = spec.get("$file") if isinstance(spec, dict) else None
                if not isinstance(reference, str) or not reference or Path(reference).is_absolute():
                    report.error("DP003", path, f"{component} requires a relative spec.$file.")
                else:
                    relative = path.parent.relative_to(resource.resolve()) / reference
                    spec_path = resolve_inside(resource, str(relative), report, path)
                    if spec_path:
                        validate_vega_spec({"Vega": "vega", "VegaLite": "vega-lite"}.get(component), spec_path, report)
            if component == "TableBrowser":
                string_props = {"queryPrefix", "browseRoute"}
                mapping_props = {"tableAliases", "recordKeyColumns"}
                reject_unknown(props, string_props | mapping_props, path, report, "TableBrowser props")
                for key in sorted(mapping_props & props.keys()):
                    mapping = props[key]
                    if not isinstance(mapping, dict) or any(
                        not name or not isinstance(target, str) or not target for name, target in mapping.items()
                    ):
                        report.error("DP071", path, f"TableBrowser {key} must map non-empty names to non-empty names.")
                for key in sorted(string_props & props.keys()):
                    if not isinstance(props[key], str) or not props[key]:
                        report.error("DP071", path, f"TableBrowser {key} must be a non-empty string.")
            if component == "DataTable":
                if props.get("queryId") not in queries:
                    report.error("DP027", path, f"Unknown table query: {props.get('queryId')!r}")
                if not isinstance(props.get("resultPath"), list) or not props["resultPath"]:
                    report.error("DP028", path, "DataTable resultPath must be a non-empty array.")
                if not isinstance(props.get("columns"), list) or not props["columns"]:
                    report.error("DP029", path, "DataTable columns must be a non-empty array.")
            if component in {"DataTable", "TodoList", "Query"}:
                validate_parameter_bindings(props, path, report, component)
            if component == "PageFilter" and isinstance(props.get("optionSource"), dict):
                option_source = props["optionSource"]
                if option_source.get("queryId") not in queries:
                    report.error(
                        "DP064", path,
                        f"Unknown PageFilter option query: {option_source.get('queryId')!r}",
                    )
                validate_parameter_bindings(option_source, path, report, "PageFilter optionSource")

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
    return {
        "id": resource_id,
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
            entry, {"path", "prefix", "data"}, project / "project.json", report,
            f"project resource at position {position}",
        )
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
        relative = entry.get("path") if isinstance(entry, dict) else None
        if isinstance(relative, str) and Path(relative).is_absolute():
            resource = Path(relative).resolve()
        else:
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
