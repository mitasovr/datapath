"""Read the same resource-owned UI assets during validation and compilation."""

from pathlib import Path


def load_ui(resource: Path, spec, checked=None):
    path = resource / "index.json"
    if not isinstance(spec, dict) or "script" not in spec or set(spec) - {"script", "styles"}:
        raise ValueError(f"{path}: expected script and optional styles paths")
    result = {}
    for key, name in (("script", "source"), ("styles", "styles")):
        if key not in spec:
            continue
        ref = spec[key]
        if not isinstance(ref, str) or not ref.strip() or Path(ref).is_absolute():
            raise ValueError(f"{path}: expected a relative {key} path")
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
