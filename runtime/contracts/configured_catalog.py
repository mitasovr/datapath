"""Load connection-owned ConfiguredAirbyteCatalog files for snapshot sources."""
import json
import re


CATALOG = re.compile(r"catalogs/[a-z][a-z0-9_]*[.](?:json|ya?ml)")


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate catalog key")
    return result


def load_yaml(text):
    try:
        import yaml
    except ImportError as exc:
        raise ValueError("YAML catalogs require PyYAML in the compiler; use JSON for standalone CLI") from exc

    class Loader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            return unique(self.construct_pairs(node, deep))

        def compose_node(self, parent, index):
            if self.check_event(yaml.AliasEvent):
                raise ValueError("YAML aliases are not supported in configured catalogs")
            return super().compose_node(parent, index)

    try:
        return yaml.load(text, Loader=Loader)
    except yaml.YAMLError as exc:
        raise ValueError("Malformed configured YAML catalog") from exc


def validate_http_entry(entry):
    if (not isinstance(entry, dict) or set(entry) - {"stream", "sync_mode", "destination_sync_mode", "cursor_field"}
            or entry.get("destination_sync_mode") != "append"
            or entry.get("sync_mode") not in ("full_refresh", "incremental")):
        raise ValueError("Expected configured stream with append destination")
    stream = entry.get("stream")
    if not isinstance(stream, dict):
        raise ValueError("Missing configured stream")
    name, namespace = stream.get("name"), stream.get("namespace")
    modes, schema = stream.get("supported_sync_modes"), stream.get("json_schema")
    if (not isinstance(name, str) or not name or (namespace is not None and not isinstance(namespace, str))
            or not isinstance(modes, list) or entry["sync_mode"] not in modes
            or not isinstance(schema, dict) or not isinstance(schema.get("properties"), dict)
            or not schema["properties"]):
        raise ValueError("Invalid configured stream identity, modes or schema")
    return namespace, name


def load_catalog(path, text, *, validate_entry=validate_http_entry):
    try:
        catalog = json.loads(text, object_pairs_hook=unique) if path.endswith(".json") else load_yaml(text)
    except (TypeError, RecursionError) as exc:
        raise ValueError("Malformed configured catalog") from exc
    if (not isinstance(catalog, dict) or set(catalog) != {"streams"}
            or not isinstance(catalog["streams"], list) or not catalog["streams"]):
        raise ValueError("Expected a nonempty ConfiguredAirbyteCatalog")
    names = [validate_entry(entry) for entry in catalog["streams"]]
    if len(names) != len(set(names)):
        raise ValueError("Repeated configured stream")
    return catalog
