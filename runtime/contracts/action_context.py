"""Semantic validation for references used by declarative component actions."""

from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path


COMPONENT_SCHEMA = Path(__file__).resolve().parent / "schemas/component.schema.json"
ACTION_CONTEXT_KEY = "x-datapath-action-context"


@dataclass(frozen=True)
class ActionContextIssue:
    element_id: str
    component: str
    prop: str
    reference_path: tuple[str | int, ...]
    reference: object
    reason: str

    @property
    def display_path(self) -> str:
        value = ""
        for segment in self.reference_path:
            if isinstance(segment, int):
                value += f"[{segment}]"
            elif value:
                value += f".{segment}"
            else:
                value = segment
        return value

    @property
    def message(self) -> str:
        return (
            f"UI element {self.element_id!r} ({self.component}) prop {self.prop!r} "
            f"action reference at {self.display_path} {self.reason}"
        )


@lru_cache(maxsize=1)
def load_component_schema() -> dict:
    return json.loads(COMPONENT_SCHEMA.read_text())


def _resolve_local_reference(schema: dict, reference: str) -> dict:
    if not reference.startswith("#/"):
        raise ValueError(f"Expected a local component schema reference: {reference}")
    value = schema
    for segment in reference[2:].split("/"):
        value = value[segment.replace("~1", "/").replace("~0", "~")]
    return value


def _component_props_schema(component: str, schema: dict) -> dict | None:
    for condition in schema.get("allOf", []):
        condition_type = (
            condition.get("if", {}).get("properties", {}).get("type", {}).get("const")
        )
        if condition_type != component:
            continue
        props = condition.get("then", {}).get("properties", {}).get("props", {})
        reference = props.get("$ref")
        return _resolve_local_reference(schema, reference) if reference else props
    return None


def _reference_expressions(value, path):
    if isinstance(value, dict):
        if "$context" in value:
            yield path + ("$context",), value["$context"]
            return
        for key, child in value.items():
            yield from _reference_expressions(child, path + (key,))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _reference_expressions(child, path + (index,))


def validate_interface_action_context(interface: object) -> list[ActionContextIssue]:
    if not isinstance(interface, dict) or not isinstance(interface.get("elements"), dict):
        return []

    elements = interface["elements"]
    parents: dict[str, set[str]] = {}
    for parent_id, element in elements.items():
        if not isinstance(element, dict):
            continue
        for child_id in element.get("children", []):
            if isinstance(child_id, str):
                parents.setdefault(child_id, set()).add(parent_id)

    def inherited_context_aliases(element_id: str) -> set[str]:
        aliases = set()
        pending = list(parents.get(element_id, set()))
        visited = set()
        while pending:
            parent_id = pending.pop()
            if parent_id in visited:
                continue
            visited.add(parent_id)
            parent = elements.get(parent_id)
            if isinstance(parent, dict) and parent.get("type") in {"Query", "ForEach", "TableBrowserQuery"}:
                props = parent.get("props")
                alias = props.get("as") if isinstance(props, dict) else None
                if isinstance(alias, str) and alias:
                    aliases.add(alias)
                if parent.get("type") == "ForEach":
                    index_alias = props.get("indexAs") if isinstance(props, dict) else None
                    if isinstance(index_alias, str) and index_alias:
                        aliases.add(index_alias)
            pending.extend(parents.get(parent_id, set()))
        return aliases

    issues = []
    for element_id, component, prop, action, context_schema in iter_interface_actions(interface):
        available_scopes = (
            set(context_schema.get("properties", {}))
            | inherited_context_aliases(element_id)
        )
        target = action.get("to") if isinstance(action, dict) else None
        if isinstance(action, dict) and action.get("type") == "navigate" and isinstance(target, dict):
            for legacy_field in ("dependency", "mount"):
                if legacy_field not in target:
                    continue
                issues.append(ActionContextIssue(
                    element_id=element_id,
                    component=component,
                    prop=prop,
                    reference_path=("props", prop, "to", legacy_field),
                    reference=target[legacy_field],
                    reason=(
                        f"uses unsupported legacy navigation field {legacy_field!r}; "
                        "use project-level resource navigation instead."
                    ),
                ))
        for reference_path, reference in _reference_expressions(
            action, ("props", prop)
        ):
            if not isinstance(reference, list) or not reference:
                reason = "must use a non-empty array path."
            elif not all(isinstance(segment, str) and segment for segment in reference):
                reason = "must use non-empty string path segments."
            elif reference[0] not in available_scopes:
                reason = f"uses unavailable context scope {reference[0]!r}."
            else:
                continue
            issues.append(ActionContextIssue(
                element_id=element_id,
                component=component,
                prop=prop,
                reference_path=reference_path,
                reference=reference,
                reason=reason,
            ))
    return issues


def iter_interface_actions(interface: object):
    if not isinstance(interface, dict) or not isinstance(interface.get("elements"), dict):
        return

    schema = load_component_schema()
    for element_id, element in interface["elements"].items():
        if not isinstance(element, dict):
            continue
        component = element.get("type")
        props = element.get("props")
        if not isinstance(component, str) or not isinstance(props, dict):
            continue
        props_schema = _component_props_schema(component, schema)
        if not isinstance(props_schema, dict):
            continue

        for prop, prop_schema in props_schema.get("properties", {}).items():
            if not isinstance(prop_schema, dict) or ACTION_CONTEXT_KEY not in prop_schema:
                continue
            if prop not in props:
                continue
            context_schema = prop_schema[ACTION_CONTEXT_KEY]
            yield element_id, component, prop, props[prop], context_schema
