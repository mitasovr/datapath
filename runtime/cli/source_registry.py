"""Persistent project source registry for a Datapath runtime instance."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess


REGISTRY_VERSION = 1


def project_directory(path: Path) -> Path:
    candidate = path.expanduser().resolve()
    if (candidate / "project.json").is_file():
        return candidate
    nested = candidate / ".datapath"
    if (nested / "project.json").is_file():
        return nested
    raise RuntimeError(f"No Datapath project found at {candidate}")


def project_id(project: Path) -> str:
    try:
        manifest = json.loads((project / "project.json").read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Cannot read {project / 'project.json'}: {error}") from error
    value = manifest.get("id") if isinstance(manifest, dict) else None
    if not isinstance(value, str) or not value:
        raise RuntimeError(f"Project manifest has no valid id: {project / 'project.json'}")
    return value


class SourceRegistry:
    def __init__(self, state: Path):
        self.path = state / "sources.json"

    def read(self) -> dict:
        if not self.path.exists():
            return {"version": REGISTRY_VERSION, "sources": []}
        try:
            value = json.loads(self.path.read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(f"Cannot read source registry {self.path}: {error}") from error
        if not isinstance(value, dict) or value.get("version") != REGISTRY_VERSION:
            raise RuntimeError(f"Unsupported source registry: {self.path}")
        if not isinstance(value.get("sources"), list):
            raise RuntimeError(f"Invalid source registry: {self.path}")
        return value

    def write(self, value: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(value, indent=2) + "\n")
        temporary.replace(self.path)

    def add(self, path: Path, watch: bool) -> dict:
        project = project_directory(path)
        source_id = project_id(project)
        registry = self.read()
        for source in registry["sources"]:
            if source.get("id") == source_id:
                if Path(source.get("path", "")).resolve() != project:
                    raise RuntimeError(
                        f"Source id {source_id!r} is already registered from {source.get('path')}"
                    )
                source["watch"] = watch
                self.write(registry)
                return source
            if Path(source.get("path", "")).resolve() == project:
                raise RuntimeError(
                    f"Project path is already registered as source {source.get('id')!r}"
                )
        source = {"id": source_id, "path": str(project), "watch": watch}
        registry["sources"].append(source)
        registry["sources"].sort(key=lambda item: item["id"])
        self.write(registry)
        return source

    def remove(self, source_id: str) -> dict:
        registry = self.read()
        for source in registry["sources"]:
            if source.get("id") == source_id:
                registry["sources"].remove(source)
                self.write(registry)
                return source
        raise RuntimeError(f"Unknown source: {source_id}")

    def sources(self) -> list[dict]:
        return list(self.read()["sources"])


def git_revision(project: Path) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(project), "rev-parse", "HEAD"],
        text=True,
        capture_output=True,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else None
