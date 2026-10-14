#!/usr/bin/env python3
"""Watch registered Datapath projects and compile validated snapshots."""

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

from source_registry import SourceRegistry, git_revision
from validation import validate_project


POLL_INTERVAL_SECONDS = 0.5
DEBOUNCE_SECONDS = 0.75
running = True


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def watched_files(project: Path):
    if not project.is_dir():
        return []
    return sorted(
        path for path in project.rglob("*")
        if path.is_file() and not any(part.startswith(".") and part != ".datapath" for part in path.parts)
    )


def source_fingerprint(sources: list[dict]) -> str:
    digest = hashlib.sha256()
    for source in sorted(sources, key=lambda item: item["id"]):
        project = Path(source["path"])
        digest.update(source["id"].encode())
        digest.update(str(project).encode())
        for path in watched_files(project):
            digest.update(str(path.relative_to(project)).encode())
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


def validate_sources(sources: list[dict]):
    reports = []
    valid = True
    for source in sources:
        project = Path(source["path"])
        report = validate_project(project)
        valid = valid and report.errors == 0
        reports.append({
            "id": source["id"],
            "path": source["path"],
            "revision": git_revision(project),
            **report.as_json(),
        })
    return valid, reports


def compile_snapshot(state: Path, instance: str, sources: list[dict], manage: Path) -> dict:
    attempted_at = utc_timestamp()
    valid, reports = validate_sources(sources)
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
        "sources": reports,
    }
    write_json_atomic(status_path, value)
    if not valid:
        return value

    command = [
        sys.executable, str(manage), "promote", "--state", str(state),
        "--instance", instance,
    ]
    for source in sources:
        command.extend(["--project", source["path"]])
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode:
        value["status"] = "failed"
        value["error"] = (result.stderr or result.stdout).strip()
        write_json_atomic(status_path, value)
        return value
    value["status"] = "ready"
    value["lastSuccessAt"] = utc_timestamp()
    value["snapshot"] = source_fingerprint(sources)
    write_json_atomic(status_path, value)
    return value


def handle_signal(_signum, _frame):
    global running
    running = False


def watch(state: Path, instance: str, manage: Path, once: bool = False):
    global running
    registry = SourceRegistry(state)
    sources = [source for source in registry.sources() if source.get("watch")]
    if not sources:
        raise RuntimeError(f"No watched sources are registered for instance {instance}")
    if once:
        result = compile_snapshot(state, instance, sources, manage)
        print(json.dumps(result, indent=2))
        return 0 if result["status"] == "ready" else 1

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    (state / "source-watcher.pid").write_text(f"{os.getpid()}\n")
    fingerprint = source_fingerprint(sources)
    pending_since = None
    try:
        while running:
            time.sleep(POLL_INTERVAL_SECONDS)
            sources = [source for source in registry.sources() if source.get("watch")]
            current = source_fingerprint(sources)
            if current != fingerprint:
                fingerprint = current
                pending_since = time.monotonic()
            if pending_since is not None and time.monotonic() - pending_since >= DEBOUNCE_SECONDS:
                result = compile_snapshot(state, instance, sources, manage)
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
