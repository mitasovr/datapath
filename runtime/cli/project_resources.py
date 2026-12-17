"""Read and atomically edit resources declared by a Datapath project."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat
import tempfile

from project_binding import resolve_project
from validation import validate_project


@contextmanager
def project_lock(project):
    import fcntl
    # The directory inode survives atomic replacement of project.json.
    fd = os.open(project, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Project already managed") from exc
        yield
    finally:
        os.close(fd)


def resolve_resource(path: Path) -> Path:
    resource = path.expanduser().resolve()
    if not resource.is_dir() or not (resource / "index.json").is_file():
        raise RuntimeError(f"Datapath resource does not exist at {resource}")
    return resource


def read_resource_id(resource: Path) -> str:
    index_path = resource / "index.json"
    try:
        index = json.loads(index_path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Cannot read resource manifest {index_path}: {error}") from error
    resource_id = index.get("id") if isinstance(index, dict) else None
    if not isinstance(resource_id, str) or not resource_id:
        raise RuntimeError(f"Resource manifest has no valid id: {index_path}")
    return resource_id


class ProjectResources:
    def __init__(self, project: Path):
        self.project = resolve_project(project)
        self.path = self.project / "project.json"

    def read(self) -> dict:
        try:
            value = json.loads(self.path.read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(f"Cannot read project manifest {self.path}: {error}") from error
        if not isinstance(value, dict) or not isinstance(value.get("resources"), list):
            raise RuntimeError(f"Invalid project manifest: {self.path}")
        return value

    def _resource_path(self, entry: dict) -> Path:
        declared = Path(entry["path"])
        return declared.resolve() if declared.is_absolute() else (self.project / declared).resolve()

    def resources(self, manifest: dict | None = None) -> list[dict]:
        manifest = manifest or self.read()
        result = []
        for entry in manifest["resources"]:
            resource = self._resource_path(entry)
            result.append({
                "id": read_resource_id(resource),
                "path": entry["path"],
                "resolvedPath": str(resource),
                "prefix": entry["prefix"],
                "isDefault": read_resource_id(resource) == manifest.get("defaultResource"),
            })
        return result

    def show(self, resource_id: str) -> dict:
        for resource in self.resources():
            if resource["id"] == resource_id:
                return resource
        raise RuntimeError(f"Unknown resource: {resource_id}")

    def _validate_candidate(self, manifest: dict) -> None:
        candidate = json.loads(json.dumps(manifest))
        for entry in candidate["resources"]:
            entry["path"] = str(self._resource_path(entry))
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / ".datapath"
            project.mkdir()
            (project / "project.json").write_text(json.dumps(candidate, indent=2) + "\n")
            report = validate_project(project)
        if report.errors:
            message = report.diagnostics[0].message if report.diagnostics else "invalid project"
            raise RuntimeError(f"Project resource edit is invalid: {message}")

    def _write(self, manifest: dict) -> None:
        with project_lock(self.project):
            self._write_locked(manifest)

    def _write_locked(self, manifest: dict) -> None:
        if not self.path.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
            raise RuntimeError(f"Project manifest is read-only: {self.path}")
        self._validate_candidate(manifest)
        temporary = self.path.with_suffix(".json.tmp")
        try:
            temporary.write_text(json.dumps(manifest, indent=2) + "\n")
            os.replace(temporary, self.path)
        finally:
            if temporary.exists():
                temporary.unlink()

    def add(self, path: Path, prefix: str) -> dict:
        manifest = self.read()
        resource = resolve_resource(path)
        resource_id = read_resource_id(resource)
        existing = self.resources(manifest)
        if any(item["id"] == resource_id for item in existing):
            raise RuntimeError(f"Duplicate resource id: {resource_id}")
        if any(Path(item["resolvedPath"]) == resource for item in existing):
            raise RuntimeError(f"Duplicate resource path: {resource}")
        try:
            stored_path = str(resource.relative_to(self.project))
        except ValueError:
            stored_path = str(resource)
        manifest["resources"].append({"path": stored_path, "prefix": prefix})
        self._write(manifest)
        return self.show(resource_id)

    def remove(self, resource_id: str) -> dict:
        manifest = self.read()
        if manifest.get("defaultResource") == resource_id:
            raise RuntimeError(
                f"Cannot remove default resource {resource_id}; select another default resource first"
            )
        resources = self.resources(manifest)
        selected = next((item for item in resources if item["id"] == resource_id), None)
        if selected is None:
            raise RuntimeError(f"Unknown resource: {resource_id}")
        manifest["resources"] = [
            entry for entry, item in zip(manifest["resources"], resources)
            if item["id"] != resource_id
        ]
        self._write(manifest)
        return selected

    def set_prefix(self, resource_id: str, prefix: str) -> dict:
        manifest = self.read()
        resources = self.resources(manifest)
        for entry, item in zip(manifest["resources"], resources):
            if item["id"] == resource_id:
                entry["prefix"] = prefix
                self._write(manifest)
                return self.show(resource_id)
        raise RuntimeError(f"Unknown resource: {resource_id}")

    def set_default(self, resource_id: str) -> dict:
        manifest = self.read()
        if not any(item["id"] == resource_id for item in self.resources(manifest)):
            raise RuntimeError(f"Unknown resource: {resource_id}")
        manifest["defaultResource"] = resource_id
        self._write(manifest)
        return self.show(resource_id)
