"""Static resource contracts and the instance-owned Python source registry."""
import importlib
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUNDLED = json.loads((ROOT / "bundled.json").read_text())
NAME = re.compile(r"source-[a-z][a-z0-9-]*")
PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
VERSION = re.compile(r"[0-9][A-Za-z0-9.!+_-]*")


def source_name(spec):
    if (not isinstance(spec, dict) or set(spec) != {"type"}
            or not isinstance(spec["type"], str) or not NAME.fullmatch(spec["type"])):
        raise ValueError("Expected a source ID only")
    return spec["type"]


def contract(spec):
    # Only the shipped catalog may select a dependency-free validation module.
    entry = BUNDLED.get(source_name(spec))
    return importlib.import_module("." + entry["directory"] + ".contract", __name__) if entry else None


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate registry key")
    return result


def registry(state):
    try:
        data = json.loads((state / "connectors.json").read_text(encoding="utf-8"), object_pairs_hook=unique)
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Expected a connector registry object")
    for name, item in data.items():
        source_name({"type":name})
        if (not isinstance(item, dict) or set(item) != {"provider","package","version","environment","entrypoint"}
                or not all(isinstance(v, str) for v in item.values())
                or item["provider"] not in ("bundled", "pypi", "wheel")
                or (item["provider"] == "bundled") != (name in BUNDLED)
                or not PACKAGE.fullmatch(item["package"]) or not VERSION.fullmatch(item["version"])
                or not NAME.fullmatch(item["entrypoint"])
                or not re.fullmatch(r"[a-f0-9]{32}", item["environment"])):
            raise ValueError(f"Invalid registry entry for {name}")
    return data


def installed(state, spec):
    name = source_name(spec)
    item = registry(state).get(name)
    if not item:
        raise ValueError(f"Connector {name} is not installed")
    path = state.resolve() / "connectors" / item["environment"] / "bin" / item["entrypoint"]
    if path.resolve() != path or not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError(f"Missing connector executable for {name}")
    return item, path
