"""Immutable frontend configuration generations with an atomic commit pointer."""

import hashlib
import json
from pathlib import Path


def write_frontend_snapshot(frontend: Path):
    index = json.loads((frontend / "index.json").read_text())
    payloads = {entry["file"]: (frontend / entry["file"]).read_bytes()
                for entry in index["resources"]}
    digest = hashlib.sha256(json.dumps(index, sort_keys=True).encode())
    for name, payload in sorted(payloads.items()):
        digest.update(name.encode())
        digest.update(payload)
    revision = digest.hexdigest()
    prefix = f"snapshots/{revision}"
    snapshot = frontend / prefix
    snapshot.mkdir(parents=True, exist_ok=True)
    for name, payload in payloads.items():
        target = snapshot / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    snapshot_index = {**index, "resources": [
        {**entry, "file": f"{prefix}/{entry['file']}"}
        for entry in index["resources"]
    ]}
    (snapshot / "index.json").write_text(json.dumps(snapshot_index, indent=2) + "\n")
    pointer = {"revision": revision, "index": f"{prefix}/index.json"}
    temporary = frontend / "revision.json.tmp"
    temporary.write_text(json.dumps(pointer) + "\n")
    temporary.replace(frontend / "revision.json")
    return pointer
