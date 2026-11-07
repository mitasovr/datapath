#!/usr/bin/env python3
"""Watch the single project bound to a Datapath runtime instance."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import tempfile
import shutil

from project_binding import ProjectBinding
from validation import validate_project


POLL_INTERVAL_SECONDS = 0.5
DEBOUNCE_SECONDS = 0.75
running = True


def git_revision(project: Path) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(project), "rev-parse", "HEAD"],
        text=True,
        capture_output=True,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else None


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def watched_files(project: Path):
    if not project.is_dir():
        return []
    return sorted(
        path for path in project.rglob("*")
        if path.is_file() and not any(part.startswith(".") and part != ".datapath" for part in path.parts)
    )


def watched_roots(project: Path) -> list[Path]:
    roots = {project.resolve()}
    try:
        manifest = json.loads((project / "project.json").read_text())
    except (OSError, json.JSONDecodeError):
        return sorted(roots)
    for entry in manifest.get("resources", []):
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            continue
        declared = Path(entry["path"])
        resource = declared.resolve() if declared.is_absolute() else (project / declared).resolve()
        roots.add(resource)
    return sorted(roots)


def project_fingerprint(project: Path) -> str:
    digest = hashlib.sha256()
    project = project.resolve()
    digest.update(str(project).encode())
    for root in watched_roots(project):
        digest.update(str(root).encode())
        for path in watched_files(root):
            digest.update(str(path.relative_to(root)).encode())
            try:
                digest.update(path.read_bytes())
            except OSError as error:
                digest.update(f"unreadable:{error}".encode())
    return digest.hexdigest()


def write_json_atomic(path: Path, value: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def publish_frontend_only(state: Path, project: Path) -> bool:
    """Compare compiled backend outputs, then commit only immutable UI files."""
    active = state / "compiled"
    if not (active / "frontend/index.json").is_file():
        return False
    scripts = Path(__file__).resolve().parents[1] / "data/scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from compile_resources import compile_project

    def backend_files(root):
        return {str(path.relative_to(root)): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
                and path.relative_to(root).parts[0] != "frontend"
                and path.name != ".compile-cache.json"}

    with tempfile.TemporaryDirectory(prefix="datapath-ui-") as temporary:
        compiled = Path(temporary) / "compiled"
        compile_project(project, compiled)
        if backend_files(active) != backend_files(compiled):
            return False
        frontend = active / "frontend"
        candidate = compiled / "frontend"
        if (frontend / "root-redirect.conf").read_bytes() != (candidate / "root-redirect.conf").read_bytes():
            return False
        def query_documents(directory):
            index = json.loads((directory / "index.json").read_text())
            return {entry["id"]: json.loads((directory / entry["file"]).read_text()).get("queries", {})
                    for entry in index["resources"]}
        # New GraphQL documents still need candidate engine smoke validation.
        if query_documents(frontend) != query_documents(candidate):
            return False
        # Immutable snapshot files are installed before the one commit pointer.
        # Keep old snapshots available to in-flight browser fetches.
        for path in sorted(candidate.rglob("*")):
            if not path.is_file() or path.name == "revision.json":
                continue
            target = frontend / path.relative_to(candidate)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and target.read_bytes() == path.read_bytes():
                continue
            pending = target.with_suffix(target.suffix + ".tmp")
            shutil.copyfile(path, pending)
            pending.replace(target)
        pointer = json.loads((candidate / "revision.json").read_text())
        write_json_atomic(frontend / "revision.json", pointer)
    return True


def compile_snapshot(state: Path, instance: str, project: Path, manage: Path) -> dict:
    attempted_at = utc_timestamp()
    project = project.resolve()
    report = validate_project(project)
    valid = report.errors == 0
    status_path = state / "diagnostics/source-watcher.json"
    previous = {}
    if status_path.exists():
        try:
            previous = json.loads(status_path.read_text())
        except (OSError, json.JSONDecodeError):
            previous = {}
    value = {
        "version": 1,
        "instance": instance,
        "status": "invalid" if not valid else "validating-runtime",
        "lastAttemptAt": attempted_at,
        "lastSuccessAt": previous.get("lastSuccessAt"),
        "project": {
            "path": str(project),
            "revision": git_revision(project),
            **report.as_json(),
        },
    }
    write_json_atomic(status_path, value)
    if not valid:
        return value

    try:
        frontend_only = publish_frontend_only(state, project)
    except (OSError, ValueError) as error:
        value.update(status="failed", error=str(error))
        write_json_atomic(status_path, value)
        return value
    if frontend_only:
        value.update(status="ready", mode="frontend-only",
                     lastSuccessAt=utc_timestamp(), snapshot=project_fingerprint(project))
        write_json_atomic(status_path, value)
        return value

    command = [
        sys.executable, str(manage), "promote", "--state", str(state),
        "--instance", instance,
    ]
    command.extend(["--project", str(project)])
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode:
        value["status"] = "failed"
        value["error"] = (result.stderr or result.stdout).strip()
        write_json_atomic(status_path, value)
        return value
    value["status"] = "ready"
    value["lastSuccessAt"] = utc_timestamp()
    value["snapshot"] = project_fingerprint(project)
    write_json_atomic(status_path, value)
    return value


def handle_signal(_signum, _frame):
    global running
    running = False


def watch(state: Path, instance: str, manage: Path, once: bool = False):
    global running
    binding = ProjectBinding(state)
    binding_value = binding.read()
    if binding_value is None:
        raise RuntimeError(f"No project is bound to instance {instance}")
    if not binding_value["watch"]:
        raise RuntimeError(f"Project watching is disabled for instance {instance}")
    project = binding.project()
    if once:
        result = compile_snapshot(state, instance, project, manage)
        print(json.dumps(result, indent=2))
        return 0 if result["status"] == "ready" else 1

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    fingerprint = project_fingerprint(project)
    (state / "source-watcher.pid").write_text(f"{os.getpid()}\n")
    pending_since = None
    try:
        while running:
            time.sleep(POLL_INTERVAL_SECONDS)
            project = binding.project()
            current = project_fingerprint(project)
            if current != fingerprint:
                fingerprint = current
                pending_since = time.monotonic()
            if pending_since is not None and time.monotonic() - pending_since >= DEBOUNCE_SECONDS:
                result = compile_snapshot(state, instance, project, manage)
                print(
                    f"{result['lastAttemptAt']} source snapshot {result['status']}",
                    flush=True,
                )
                pending_since = None
    finally:
        (state / "source-watcher.pid").unlink(missing_ok=True)
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--instance", required=True)
    parser.add_argument("--manage", required=True, type=Path)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    return watch(args.state.resolve(), args.instance, args.manage.resolve(), args.once)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1)
