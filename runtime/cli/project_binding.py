"""Persist one project or root installation per Datapath runtime instance."""

from __future__ import annotations

import json
from pathlib import Path
import re
import tempfile
import uuid


BINDING_VERSION = 1
ROOT_BINDING_VERSION = 2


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
            or value.get("version") not in (BINDING_VERSION, ROOT_BINDING_VERSION)
            or not isinstance(value.get("path"), str)
            or not isinstance(value.get("watch"), bool)
        ):
            raise RuntimeError(f"Invalid project binding: {self.path}")
        if value["version"] == ROOT_BINDING_VERSION:
            if (value["watch"] or not Path(value["path"]).is_absolute()
                    or not isinstance(value.get("root"), str)
                    or not re.fullmatch(r"[a-z][a-z0-9_]*", value["root"])
                    or not isinstance(value.get("installationId"), str)
                    or not re.fullmatch(r"app_[0-9a-f]{32}", value["installationId"])):
                raise RuntimeError(f"Invalid root binding: {self.path}")
        elif "root" in value:
            raise RuntimeError(f"Invalid project binding: {self.path}")
        return value

    def select_root(self, catalog: Path, root: str) -> dict:
        """Prepare a binding without persisting an unvalidated selection."""
        path = str(catalog.expanduser().resolve())
        current = self.read()
        if current is not None:
            if current.get("root") != root or current["path"] != path:
                raise RuntimeError(f"Runtime instance is already bound to {current['path']}")
            return current
        return {"version": ROOT_BINDING_VERSION, "path": path, "root": root,
                "installationId": "app_" + uuid.uuid4().hex, "watch": False}

    def bind(self, path: Path, *, watch: bool) -> dict:
        project = resolve_project(path)
        current = self.read()
        if current is not None and ("root" in current or Path(current["path"]).resolve() != project):
            raise RuntimeError(
                f"Runtime instance is already bound to project {current['path']}"
            )
        value = {"version": BINDING_VERSION, "path": str(project), "watch": watch}
        if current is None:
            return self.create(value)
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(value, indent=2) + "\n")
        temporary.replace(self.path)
        return value

    def create(self, value: dict) -> dict:
        """Publish the complete first binding without replacing a concurrent selection."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent) as temporary:
            temporary.write(json.dumps(value, indent=2) + "\n")
            temporary.flush()
            try:
                self.path.hardlink_to(temporary.name)
            except FileExistsError as exc:
                raise RuntimeError("Runtime instance is already bound") from exc
        return value

    def project(self) -> Path:
        value = self.read()
        if value is None:
            raise RuntimeError(f"Runtime instance has no project binding: {self.path}")
        if "root" in value:
            raise RuntimeError("Runtime instance is already bound to a root resource")
        return resolve_project(Path(value["path"]))
