"""One isolated PyAirbyte read. The caller owns persistence and timeouts."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from connectors import source_name

# Schema compilation only needs YAML and JSON Schema.
if __name__ != "__main__":
    import airbyte
    from airbyte_protocol.models import ConfiguredAirbyteCatalog
import jsonschema
import yaml


class ManifestLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep)
        if len(mapping) != len(node.value):
            raise ValueError("Duplicate YAML key")
        return mapping


def validate_declaration(value):
    if isinstance(value, dict):
        if str(value.get("type", "")).startswith("Custom") or "class_name" in value:
            raise ValueError("Custom components are disabled")
        for key, child in value.items():
            if not isinstance(key, str) or key.startswith("__"):
                raise ValueError("Reserved configuration key")
            validate_declaration(child)
    elif isinstance(value, list):
        for item in value:
            validate_declaration(item)


def load_manifest(text):
    manifest = yaml.load(text, Loader=ManifestLoader)
    if not isinstance(manifest, dict) or manifest.get("type") != "DeclarativeSource":
        raise ValueError("Expected a declarative source")
    validate_declaration(manifest)
    return manifest


def messages(lines):
    for line in lines:
        message = json.loads(line)
        trace = message.get("trace") or {}
        if trace.get("type") == "ERROR" or (trace.get("stream_status") or {}).get("status") == "INCOMPLETE":
            raise ValueError("Incomplete Airbyte read")
        yield message


def merge_state(previous, message):
    """Retain the latest opaque checkpoint for every stream namespace and name."""
    kind = message.get("type", "LEGACY")
    if kind in ("GLOBAL", "LEGACY"):
        return [message]
    if kind != "STREAM":
        raise ValueError("Unknown Airbyte state type")

    def identity(item):
        descriptor = item["stream"]["stream_descriptor"]
        return descriptor.get("namespace"), descriptor["name"]

    states = {identity(item): item for item in previous if item.get("type") == "STREAM"}
    states[identity(message)] = message
    return list(states.values())


def get_source(manifest, config, executable=None):
    if manifest.get("type") == "DeclarativeSource":
        validate_declaration(manifest)
        return airbyte.get_source("source-datapath", source_manifest=manifest, config=config)
    source_name(manifest)
    if not executable or not Path(executable).is_absolute():
        raise ValueError("Missing installed connector")
    os.environ["DATAPATH_SOURCE_EXECUTABLE"] = str(executable)
    return airbyte.get_source(manifest["type"], config=config, install_if_missing=False,
                              local_executable=Path(__file__).with_name("launch_source.py"))


def read(manifest, config, state, configured, executable=None, capabilities=None):
    source = get_source(manifest, config, executable)
    schema = (manifest["spec"]["connection_specification"] if manifest["type"] == "DeclarativeSource"
              else source.config_spec)
    jsonschema.Draft7Validator(schema).validate(config)
    catalog = ConfiguredAirbyteCatalog.model_validate(configured)
    available = source.discovered_catalog.streams
    discovered = {(item.namespace, item.name): item for item in available}
    if len(discovered) != len(available):
        raise ValueError("Duplicate stream in discovered catalog")
    default_namespace = (capabilities or {}).get("defaultNamespace")
    streams = {}
    for entry in catalog.streams:
        stream = entry.stream
        identity = (stream.namespace, stream.name)
        original = discovered.get(identity)
        if original is None and default_namespace and stream.namespace == default_namespace:
            original = discovered.get((None, stream.name))
        if original is None or entry.sync_mode not in original.supported_sync_modes:
            raise ValueError(f"Unknown stream or unsupported mode: {identity}")
        if not set(stream.json_schema["properties"]) <= original.json_schema["properties"].keys():
            raise ValueError(f"Unknown configured fields: {identity}")
        if (stream.source_defined_primary_key is not None
                and stream.source_defined_primary_key != original.source_defined_primary_key):
            raise ValueError("Configured primary key differs from the source")
        jsonschema.Draft7Validator.check_schema(stream.json_schema)
        streams[identity] = (original, jsonschema.Draft7Validator(original.json_schema),
                             jsonschema.Draft7Validator(stream.json_schema))
    if not streams or len(streams) != len(catalog.streams):
        raise ValueError("Expected distinct streams")
    Path("config.json").write_text(json.dumps(config))
    Path("catalog.json").write_text(catalog.model_dump_json(exclude_none=True))
    Path("state.json").write_text(json.dumps(state))
    records = []
    keys = set()
    # Packaged snapshot sources finish each stream with a fresh checkpoint.
    # A terminated local executable may otherwise look like a clean EOF.
    pending = set(streams) if (capabilities or {}).get("requireStreamState") else set()
    # PyAirbyte's convenience get_records drops protocol STATE messages.
    args = ["read", "--config", "config.json", "--catalog", "catalog.json", "--state", "state.json"]
    for message in messages(source.executor.execute(args)):
        if message.get("state"):
            checkpoint = message["state"]
            if checkpoint.get("type") == "STREAM":
                descriptor = checkpoint["stream"]["stream_descriptor"]
                key = (descriptor.get("namespace"), descriptor["name"])
                if key not in streams:
                    raise ValueError("Unexpected stream checkpoint")
                pending.discard(key)
            state = merge_state(state, checkpoint)
        if message.get("record"):
            record = message["record"]
            identity = (record.get("namespace"), record["stream"])
            stream, validator, projection = streams[identity]
            row = record["data"]
            validator.validate(row)
            if stream.source_defined_primary_key:
                key = [identity]
                for path in stream.source_defined_primary_key:
                    value = row
                    for part in path:
                        value = value[part]
                    key.append(value)
                if tuple(key) in keys:
                    raise ValueError("Duplicate record")
                keys.add(tuple(key))
            data = {k: row[k] for k in projection.schema["properties"] if k in row}
            projection.validate(data)
            if len(streams) > 1:
                data = {"namespace": identity[0], "stream": identity[1], "data": data}
            records.append(data)
    if pending:
        raise ValueError("Incomplete Airbyte stream checkpoints")
    if not records:
        raise ValueError("Empty snapshot")
    return {"records": records, "state": state}


if __name__ == "__main__":
    job = json.load(sys.stdin)
    os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.defpath
    manifest = job["manifest"]
    if isinstance(manifest, str):
        manifest = load_manifest(manifest)
    action = job.get("action", "read")
    if action in ("read", "check") or manifest["type"] != "DeclarativeSource":
        import airbyte
        from airbyte_protocol.models import ConfiguredAirbyteCatalog
    if action == "read":
        result = read(manifest, job["config"], job["state"], job["configuredCatalog"], job.get("executable"), job.get("capabilities"))
    else:
        config = job["config"]
        schema = (manifest["spec"]["connection_specification"] if manifest["type"] == "DeclarativeSource"
                  else get_source(manifest, config, job.get("executable")).config_spec)
        validator = jsonschema.Draft7Validator(schema)
        if action == "describe":
            result = {"connectionSchema": schema, "defaultValid": validator.is_valid(config),
                      "emptyValid": validator.is_valid({})}
        elif action == "check":
            validator.validate(config)
            get_source(manifest, config, job.get("executable")).check()
            result = True
        else:
            result = {} if validator.is_valid(config) else schema
    Path("result.json").write_text(json.dumps(result, allow_nan=False))
