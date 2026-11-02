"""Persist the single project assigned to a Datapath runtime instance."""

from __future__ import annotations

import json
from pathlib import Path


BINDING_VERSION = 1


def resolve_project(path: Path) -> Path:
    candidate = path.expanduser().resolve()
    if (candidate / "project.json").is_file():
        return candidate
    nested = candidate / ".datapath"
    if (nested / "project.json").is_file():
        return nested.resolve()
    raise RuntimeError(f"Datapath project does not exist at {candidate}")


class ProjectBinding:
    def __init__(self, state: Path):
        self.path = state / "project-binding.json"

    def read(self) -> dict | None:
        if not self.path.exists():
            return None
        try:
            value = json.loads(self.path.read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(f"Cannot read project binding {self.path}: {error}") from error
        if (
            not isinstance(value, dict)
            or value.get("version") != BINDING_VERSION
            or not isinstance(value.get("path"), str)
            or not isinstance(value.get("watch"), bool)
        ):
            raise RuntimeError(f"Invalid project binding: {self.path}")
        return value

    def bind(self, path: Path, *, watch: bool) -> dict:
        project = resolve_project(path)
        current = self.read()
        if current is not None and Path(current["path"]).resolve() != project:
            raise RuntimeError(
                f"Runtime instance is already bound to project {current['path']}"
            )
        value = {"version": BINDING_VERSION, "path": str(project), "watch": watch}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(value, indent=2) + "\n")
        temporary.replace(self.path)
        return value

    def project(self) -> Path:
        value = self.read()
        if value is None:
            raise RuntimeError(f"Runtime instance has no project binding: {self.path}")
        return resolve_project(Path(value["path"]))
