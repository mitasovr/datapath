"""Instance-owned Python source registry."""
import json
import os
import re

NAME = re.compile(r"source-[a-z][a-z0-9-]*")
PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
VERSION = re.compile(r"[0-9][A-Za-z0-9.!+_-]*")


def source_name(spec):
    if (not isinstance(spec, dict) or set(spec) != {"type"}
            or not isinstance(spec["type"], str) or not NAME.fullmatch(spec["type"])):
        raise ValueError("Expected a source ID only")
    return spec["type"]


def capabilities(options):
    """Validate optional host requirements advertised by an installed source."""
    if not isinstance(options, dict) or set(options) - {"fileInputs", "defaultNamespace", "requireStreamState"}:
        raise ValueError("Invalid x-datapath connector options")
    fields = options.get("fileInputs", [])
    if not isinstance(fields, list) or not all(isinstance(k, str) and k for k in fields):
        raise ValueError("Expected file input names")
    if "defaultNamespace" in options and not (isinstance(options["defaultNamespace"], str) and options["defaultNamespace"]):
        raise ValueError("Expected a default namespace")
    if not isinstance(options.get("requireStreamState", False), bool):
        raise ValueError("Expected a boolean requireStreamState")
    return options


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate registry key")
    return result


def registry(state, replacing=()):
    try:
        data = json.loads((state / "connectors.json").read_text(encoding="utf-8"), object_pairs_hook=unique)
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Expected a connector registry object")
    for name, item in list(data.items()):
        source_name({"type":name})
        # Permit an explicit install to replace an obsolete provider atomically.
        if isinstance(item, dict) and name in replacing and item.get("provider") not in ("pypi", "wheel"):
            del data[name]
            continue
        if isinstance(item, dict):
            capabilities(item.get("capabilities", {}))
        if (not isinstance(item, dict) or set(item) - {"capabilities"} != {"provider","package","version","environment","entrypoint"}
                or not all(isinstance(v, str) for k, v in item.items() if k != "capabilities")
                or item["provider"] not in ("pypi", "wheel")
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
