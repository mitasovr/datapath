#!/usr/bin/env python3
"""Datapath project CLI."""

import argparse
import json
import os
from pathlib import Path
import platform
import re
import signal
import subprocess
import sys
import time

from validation import validate_project
from source_registry import SourceRegistry, git_revision, project_directory


RUNTIME = Path(__file__).resolve().parents[1]
REPOSITORY = RUNTIME.parent
DEFAULT_PROJECT = REPOSITORY / "examples/ui-vega/.datapath"
VERSION = "0.1.0"


def development_checkout():
    return (REPOSITORY / ".git").exists()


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


def watcher_pid(state: Path):
    path = state / "source-watcher.pid"
    try:
        pid = int(path.read_text().strip())
    except (OSError, ValueError):
        return None
    result = subprocess.run(
        ["ps", "-p", str(pid), "-o", "command="],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode or "source_watcher.py" not in result.stdout or str(state) not in result.stdout:
        path.unlink(missing_ok=True)
        return None
    return pid


def start_source_watcher(state: Path, instance: str, manage: Path):
    watched = [source for source in SourceRegistry(state).sources() if source.get("watch")]
    if not watched or watcher_pid(state):
        return
    state.mkdir(parents=True, exist_ok=True)
    log = (state / "source-watcher.log").open("a")
    subprocess.Popen(
        [
            sys.executable, str(Path(__file__).resolve().with_name("source_watcher.py")),
            "--state", str(state), "--instance", instance, "--manage", str(manage),
        ],
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    log.close()
    for _ in range(20):
        if watcher_pid(state):
            print(f"Source watcher started for instance {instance}.")
            return
        time.sleep(0.05)
    raise RuntimeError(f"Source watcher failed to start; see {state / 'source-watcher.log'}")


def stop_source_watcher(state: Path, instance: str):
    pid = watcher_pid(state)
    if not pid:
        return
    os.kill(pid, signal.SIGTERM)
    for _ in range(30):
        if not watcher_pid(state):
            print(f"Source watcher stopped for instance {instance}.")
            return
        time.sleep(0.1)
    raise RuntimeError(f"Source watcher did not stop for instance {instance}")


def configured_port(state: Path):
    env_file = state / "runtime.env"
    if not env_file.exists():
        return "3281"
    for line in env_file.read_text().splitlines():
        if line.startswith("DATAPATH_GRAPHQL_PORT="):
            return line.split("=", 1)[1]
    return "3281"


def source_status(source):
    project = Path(source["path"])
    report = validate_project(project)
    return {
        **source,
        "exists": project.is_dir(),
        "valid": report.errors == 0,
        "revision": git_revision(project),
        "errors": report.errors,
        "warnings": report.warnings,
        "diagnostics": report.as_json()["diagnostics"],
    }


def manage_sources(args):
    state = instance_state(args.instance)
    registry = SourceRegistry(state)
    if args.source_command == "add":
        project = project_directory(args.path)
        report = validate_project(project)
        print_report(report)
        if report.errors:
            raise SystemExit(1)
        source = registry.add(project, args.watch)
        print(f"Registered source {source['id']} from {source['path']}")
        return
    if args.source_command == "remove":
        source = registry.remove(args.source_id)
        print(f"Removed source {source['id']} from instance {args.instance}")
        return
    sources = registry.sources()
    if args.source_command == "status" and args.source_id:
        sources = [source for source in sources if source.get("id") == args.source_id]
        if not sources:
            raise RuntimeError(f"Unknown source: {args.source_id}")
    values = [source_status(source) for source in sources]
    watcher_status = state / "diagnostics/source-watcher.json"
    last_build = None
    if watcher_status.exists():
        try:
            last_build = json.loads(watcher_status.read_text())
        except (OSError, json.JSONDecodeError):
            last_build = {"status": "unreadable"}
    if getattr(args, "json_output", False):
        print(json.dumps({
            "instance": args.instance,
            "watcherRunning": watcher_pid(state) is not None,
            "lastBuild": last_build,
            "sources": values,
        }, indent=2))
        return
    if not values:
        print(f"No sources registered for instance {args.instance}.")
        return
    for value in values:
        if args.source_command == "list":
            print(f"{value['id']}\t{value['path']}\twatch={'on' if value['watch'] else 'off'}")
        else:
            revision = value["revision"] or "not-a-git-checkout"
            validity = "valid" if value["valid"] else f"invalid ({value['errors']} errors)"
            print(f"{value['id']}: {validity}, revision={revision}, watch={'on' if value['watch'] else 'off'}")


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
    source_parser = commands.add_parser("source", help="Manage projects attached to an instance")
    source_commands = source_parser.add_subparsers(dest="source_command", required=True)
    source_add = source_commands.add_parser("add", help="Register and validate a project source")
    source_add.add_argument("path", type=Path)
    source_add.add_argument("--watch", action="store_true")
    source_add.add_argument("--instance", default="local")
    source_list = source_commands.add_parser("list", help="List registered project sources")
    source_list.add_argument("--instance", default="local")
    source_list.add_argument("--json", action="store_true", dest="json_output")
    source_status_parser = source_commands.add_parser("status", help="Validate registered project sources")
    source_status_parser.add_argument("source_id", nargs="?")
    source_status_parser.add_argument("--instance", default="local")
    source_status_parser.add_argument("--json", action="store_true", dest="json_output")
    source_remove = source_commands.add_parser("remove", help="Remove a registered project source")
    source_remove.add_argument("source_id")
    source_remove.add_argument("--instance", default="local")
    for command in ("start", "restart", "stop", "status"):
        runtime_parser = commands.add_parser(command, help=f"{command.title()} a Datapath runtime instance")
        runtime_parser.add_argument("--project", type=Path)
        runtime_parser.add_argument("--instance", default="local")
    logs_parser = commands.add_parser("logs", help="Show runtime service logs")
    logs_parser.add_argument("service", nargs="?", choices=["steampipe", "connector", "engine", "gateway"])
    logs_parser.add_argument("--follow", action="store_true")
    logs_parser.add_argument("--tail", type=int, default=200)
    logs_parser.add_argument("--instance", default="local")
    config_parser = commands.add_parser("config", help="Read or update instance configuration")
    config_commands = config_parser.add_subparsers(dest="config_command", required=True)
    config_get = config_commands.add_parser("get")
    config_get.add_argument("key", choices=["port"])
    config_get.add_argument("--instance", default="local")
    config_set = config_commands.add_parser("set")
    config_set.add_argument("key", choices=["port"])
    config_set.add_argument("value", type=int)
    config_set.add_argument("--instance", default="local")
    args = parser.parse_args()

    if args.command == "init":
        init_project(args.directory)
        return
    if args.command == "source":
        manage_sources(args)
        return

    manage = RUNTIME / "data/scripts/manage.py"
    state = instance_state(getattr(args, "instance", "local"))
    if args.command == "config":
        if args.config_command == "get":
            print(configured_port(state))
            return
        run_checked([
            sys.executable, str(manage), "config-port", "--port", str(args.value),
            "--state", str(state), "--instance", args.instance,
        ])
        print(f"Run 'datapath start --instance {args.instance}' or restart it to apply the new port.")
        return
    if args.command == "logs":
        command = [
            sys.executable, str(manage), "logs", "--tail", str(args.tail),
            "--state", str(state), "--instance", args.instance,
        ]
        if args.follow:
            command.append("--follow")
        if args.service:
            command.extend(["--service", args.service])
        run_checked(command)
        return

    project = (getattr(args, "project", None) or default_project()).resolve()
    if args.command in {"stop", "status"}:
        if args.command == "stop":
            stop_source_watcher(state, args.instance)
        run_checked([
            sys.executable, str(manage), args.command,
            "--project", str(project), "--state", str(state),
            "--instance", args.instance,
        ])
        if args.command == "status":
            status = "running" if watcher_pid(state) else "stopped"
            print(f"Source watcher: {status}")
        return
    if args.command in {"start", "restart"}:
        environment = os.environ.copy()
        environment.setdefault("DATAPATH_VERSION", "dev" if development_checkout() else VERSION)
        registered = SourceRegistry(state).sources()
        projects = [Path(source["path"]) for source in registered] or [project]
        for registered_project in projects:
            registered_report = validate_project(registered_project)
            print_report(registered_report)
            if registered_report.errors:
                raise SystemExit(1)
        if args.command == "restart":
            stop_source_watcher(state, args.instance)
        command = [
            sys.executable, str(manage), "start",
            "--state", str(state),
            "--instance", args.instance,
        ]
        if development_checkout():
            command.append("--build-images")
        for registered_project in projects:
            command.extend(["--project", str(registered_project)])
        try:
            run_checked(command, env=environment)
        except Exception:
            if args.command == "restart":
                start_source_watcher(state, args.instance, manage)
            raise
        start_source_watcher(state, args.instance, manage)
        return

    report = validate_project(project)
    print_report(report, getattr(args, "json_output", False))
    if report.errors:
        raise SystemExit(1)
    if args.command == "validate":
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
