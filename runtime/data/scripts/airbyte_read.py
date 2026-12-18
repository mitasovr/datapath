"""One isolated PyAirbyte read. The caller owns persistence and timeouts."""
import json
import sys
from pathlib import Path

import airbyte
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


def read(manifest, config, state):
    validate_declaration(config)
    # Passing a mapping prevents automatic loading of adjacent components.py.
    source = airbyte.get_source("source-datapath", source_manifest=manifest, config=config)
    catalog = source.get_configured_catalog()
    streams = {}
    for entry in catalog.streams:
        stream = entry.stream
        streams[stream.namespace, stream.name] = (stream, jsonschema.Draft7Validator(stream.json_schema))
    if not streams or len(streams) != len(catalog.streams):
        raise ValueError("Expected distinct streams")
    Path("config.json").write_text(json.dumps(config))
    Path("catalog.json").write_text(catalog.model_dump_json(exclude_none=True))
    Path("state.json").write_text(json.dumps(state))
    records = []
    keys = set()
    # PyAirbyte's convenience get_records drops protocol STATE messages.
    args = ["read", "--config", "config.json", "--catalog", "catalog.json", "--state", "state.json"]
    for message in messages(source.executor.execute(args)):
        if message.get("state"):
            state = merge_state(state, message["state"])
        if message.get("record"):
            record = message["record"]
            identity = (record.get("namespace"), record["stream"])
            stream, validator = streams[identity]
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
            data = {k: row[k] for k in stream.json_schema["properties"] if k in row}
            if len(streams) > 1:
                data = {"namespace": identity[0], "stream": identity[1], "data": data}
            records.append(data)
    if not records:
        raise ValueError("Empty snapshot")
    return {"records": records, "state": state}


if __name__ == "__main__":
    job = json.load(sys.stdin)
    result = read(load_manifest(job["manifest"]), {}, job["state"])
    Path("result.json").write_text(json.dumps(result, allow_nan=False))
