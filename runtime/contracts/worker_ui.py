"""Read the same resource-owned UI assets during validation and compilation."""

from pathlib import Path

# Match the ECMAScript whitespace set used by JSON Schema and the web host.
SLOT_WHITESPACE = "\t\n\v\f\r \xa0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff" + "".join(
    map(chr, range(0x2000, 0x200B))
)


def validate_ui(spec):
    """Check declarations without reading or interpreting the bundle."""
    if not isinstance(spec, dict) or "script" not in spec or set(spec) - {"script", "styles", "slots"}:
        raise ValueError("Expected ui.script with optional styles and slots")
    for key in ("script", "styles"):
        if key in spec:
            ref = spec[key]
            if not isinstance(ref, str) or not ref.strip() or Path(ref).is_absolute():
                raise ValueError(f"Expected a relative ui.{key} path")
    slots = spec.get("slots", {})
    if not isinstance(slots, dict) or set(slots) - {"hosts", "provides"}:
        raise ValueError("ui.slots must be an object with only hosts and provides")
    for role, names in slots.items():
        if not isinstance(names, list) or any(
            not isinstance(name, str) or not name.strip(SLOT_WHITESPACE) for name in names
        ):
            raise ValueError(f"ui.slots.{role} must be an array of nonempty names")
        if len(set(names)) != len(names):
            raise ValueError(f"Duplicate slot name in ui.slots.{role}")


def load_ui(resource: Path, spec, checked=None):
    validate_ui(spec)
    result = {}
    for key, name in (("script", "source"), ("styles", "styles")):
        if key not in spec:
            continue
        ref = spec[key]
        asset = (resource / ref).resolve()
        if "rest-connections" in asset.parts or not asset.is_relative_to(resource.resolve()):
            raise ValueError(f"Path escapes resource directory: {ref}")
        if not asset.is_file():
            raise ValueError(f"Resource file does not exist: {asset}")
        with asset.open("rb") as stream:
            data = stream.read(800_001)
        if len(data) > 800_000:
            raise ValueError(f"Resource worker {key} exceeds its size limit")
        result[name] = data.decode("utf-8")
        if checked is not None:
            checked.add(asset)
    return result
