#!/usr/bin/env python3
"""Datapath project CLI."""

import argparse
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

from validation import validate_project


RUNTIME = Path(__file__).resolve().parents[1]
REPOSITORY = RUNTIME.parent
DEFAULT_PROJECT = REPOSITORY / "examples/ui-vega/.datapath"
VERSION = "0.1.0"


def data_home():
    override = os.environ.get("DATAPATH_DATA_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if platform.system() == "Darwin":
        return Path.home() / "Library/Application Support/Datapath"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "datapath"


def instance_state(name: str):
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", name):
        raise RuntimeError("Instance name must start with a letter and contain lowercase letters, digits, '_' or '-'.")
    return data_home() / "instances" / name


def default_project():
    candidate = Path.cwd() / ".datapath"
    return candidate if candidate.is_dir() else DEFAULT_PROJECT


def print_report(report, json_output=False):
    if json_output:
        print(json.dumps(report.as_json(), indent=2))
        return
    for item in report.diagnostics:
        print(f"{item.severity.upper()} {item.code} {item.file}: {item.message}")
        if item.hint:
            print(f"  hint: {item.hint}")
    symbol = "PASS" if report.errors == 0 else "FAIL"
    print(
        f"{symbol}: {report.errors} error(s), {report.warnings} warning(s), "
        f"{len(report.checked_files)} file(s) checked."
    )


def init_project(destination: Path):
    project = destination.resolve() / ".datapath"
    manifest = project / "project.json"
    if manifest.exists():
        raise RuntimeError(f"Project already exists: {manifest}")
    resource = project / "resources/main"
    resource.mkdir(parents=True)
    project_id = re.sub(r"[^A-Za-z0-9_-]+", "_", destination.resolve().name)
    if not project_id or not project_id[0].isalpha():
        project_id = "project_" + project_id
    (project / "project.json").write_text(json.dumps({
        "version": 1,
        "id": project_id,
        "resources": [{"path": "resources/main"}],
    }, indent=2) + "\n")
    (resource / "index.json").write_text(json.dumps({
        "version": 1,
        "id": "main",
        "entrypoint": {"interface": "main"},
        "interfaces": [{"id": "main", "file": "ui/main.json"}],
        "queries": [],
        "visualizations": [],
    }, indent=2) + "\n")
    (resource / "ui").mkdir()
    (resource / "ui/main.json").write_text(json.dumps({
        "root": "main",
        "elements": {"main": {"type": "Main", "props": {}, "children": []}},
    }, indent=2) + "\n")
    print(f"Initialized Datapath project at {project}")


def resource_directory(project: Path, selected: str | None):
    manifest = json.loads((project / "project.json").read_text())
    resources = manifest["resources"]
    if selected:
        for entry in resources:
            candidate = (project / entry["path"]).resolve()
            index = json.loads((candidate / "index.json").read_text())
            if index["id"] == selected:
                return candidate
        raise RuntimeError(f"Unknown resource: {selected}")
    if len(resources) != 1:
        raise RuntimeError("Select a UI resource with --resource when the project has multiple resources.")
    return (project / resources[0]["path"]).resolve()


def run_checked(command, **kwargs):
    result = subprocess.run(command, **kwargs)
    if result.returncode:
        raise RuntimeError(f"Command failed with exit code {result.returncode}: {command[0]}")


def main():
    parser = argparse.ArgumentParser(prog="datapath")
    parser.add_argument("--version", action="version", version=f"datapath {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)
    init_parser = commands.add_parser("init", help="Create a minimal .datapath project")
    init_parser.add_argument("directory", nargs="?", type=Path, default=Path.cwd())
    validate_parser = commands.add_parser("validate", help="Validate an entire project")
    validate_parser.add_argument("--project", type=Path)
    validate_parser.add_argument("--json", action="store_true", dest="json_output")
    dev_parser = commands.add_parser("dev", help="Validate and run data plus frontend runtimes")
    dev_parser.add_argument("--project", type=Path)
    dev_parser.add_argument("--resource")
    dev_parser.add_argument("--instance", default="development")
    for command in ("start", "stop", "status"):
        runtime_parser = commands.add_parser(command, help=f"{command.title()} a Datapath runtime instance")
        runtime_parser.add_argument("--project", type=Path)
        runtime_parser.add_argument("--instance", default="local")
    args = parser.parse_args()

    if args.command == "init":
        init_project(args.directory)
        return

    project = (args.project or default_project()).resolve()
    manage = RUNTIME / "data/scripts/manage.py"
    state = instance_state(getattr(args, "instance", "local"))
    if args.command in {"stop", "status"}:
        run_checked([
            sys.executable, str(manage), args.command,
            "--project", str(project), "--state", str(state),
            "--instance", args.instance,
        ])
        return
    report = validate_project(project)
    print_report(report, getattr(args, "json_output", False))
    if report.errors:
        raise SystemExit(1)
    if args.command == "validate":
        return

    if args.command == "start":
        environment = os.environ.copy()
        environment.setdefault("DATAPATH_VERSION", VERSION)
        run_checked([
            sys.executable, str(manage), "start",
            "--project", str(project), "--state", str(state),
            "--instance", args.instance,
        ], env=environment)
        return

    selected_resource = resource_directory(project, args.resource)
    run_checked([
        sys.executable, str(manage), "start", "--project", str(project),
        "--state", str(state), "--instance", args.instance, "--build-images",
    ])
    environment = os.environ.copy()
    environment["DATAPATH_RESOURCE"] = str(selected_resource)
    try:
        run_checked(
            ["pnpm", "--dir", str(RUNTIME / "frontend"), "--filter", "@datapath/web", "exec", "vite"],
            env=environment,
        )
    except KeyboardInterrupt:
        pass
    finally:
        subprocess.run([
            sys.executable, str(manage), "stop", "--project", str(project),
            "--state", str(state), "--instance", args.instance,
        ], check=False)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError) as error:
        print(f"ERROR DP900: {error}", file=sys.stderr)
        raise SystemExit(1)
