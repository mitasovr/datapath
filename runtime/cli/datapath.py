#!/usr/bin/env python3
"""Datapath application CLI."""

import argparse
import json
import os
from pathlib import Path
import platform
import re
import signal
import shutil
import subprocess
import sys
import tempfile
import time

from validation import validate_application, validate_project
from project_binding import resolve_project
from project_resources import ProjectResources


RUNTIME = Path(__file__).resolve().parents[1]
REPOSITORY = RUNTIME.parent
DEFAULT_PROJECT = REPOSITORY / "examples/basic/.datapath"
VERSION = "0.1.0"
AGENT_EXECUTABLES = {
    "codex": ("codex",),
    "claude": ("claude",),
    "cursor": ("cursor", "cursor-agent"),
}
AGENT_HOME_DIRECTORIES = {
    "codex": ".codex",
    "claude": ".claude",
    "cursor": ".cursor",
}
AGENT_MACOS_APPLICATIONS = {
    "codex": ("ChatGPT.app", "Codex.app"),
    "claude": ("Claude.app",),
    "cursor": ("Cursor.app",),
}
AGENT_SKILL_DIRECTORIES = {
    "codex": (".codex/skills", ".agents/skills"),
    "claude": (".claude/skills", ".claude/skills"),
    "cursor": (".cursor/skills", ".cursor/skills"),
}
SKILL_NAME = "datapath-runtime"
MANAGED_SKILL_MARKER = ".datapath-managed.json"


def development_checkout():
    return (REPOSITORY / ".git").exists()


def default_project():
    candidate = Path.cwd() / ".datapath"
    return candidate if candidate.is_dir() else DEFAULT_PROJECT


def bundled_skill():
    skill = REPOSITORY / "skills" / SKILL_NAME
    if not (skill / "SKILL.md").is_file():
        raise RuntimeError(f"Bundled skill is missing: {skill}")
    return skill


def agent_detection(
    agent: str,
    home: Path | None = None,
    applications: Path | None = None,
):
    home = home or Path.home()
    applications = applications or Path("/Applications")
    executable = next(
        (path for name in AGENT_EXECUTABLES[agent] if (path := shutil.which(name))),
        None,
    )
    evidence = []
    if executable:
        evidence.append(f"cli:{executable}")
    home_directory = home / AGENT_HOME_DIRECTORIES[agent]
    if home_directory.is_dir():
        evidence.append(f"home:{home_directory}")
    if platform.system() == "Darwin":
        for application in AGENT_MACOS_APPLICATIONS[agent]:
            path = applications / application
            if path.is_dir():
                evidence.append(f"app:{path}")
                break
    return {
        "detected": bool(evidence),
        "cliAvailable": executable is not None,
        "evidence": evidence,
    }


def detected_agents():
    return [agent for agent in AGENT_EXECUTABLES if agent_detection(agent)["detected"]]


def agent_skill_target(agent: str, scope: str, project_root: Path | None = None):
    user_directory, project_directory = AGENT_SKILL_DIRECTORIES[agent]
    root = Path.home() if scope == "user" else (project_root or Path.cwd()).resolve()
    return root / (user_directory if scope == "user" else project_directory) / SKILL_NAME


def skill_install_status(agent: str, scope: str, project_root: Path | None = None):
    target = agent_skill_target(agent, scope, project_root)
    source = bundled_skill().resolve()
    installed = target.exists() or target.is_symlink()
    managed = False
    method = None
    version = None
    if target.is_symlink():
        method = "link"
        try:
            managed = target.resolve() == source
        except OSError:
            managed = False
    elif target.is_dir():
        marker = target / MANAGED_SKILL_MARKER
        if marker.is_file():
            try:
                metadata = json.loads(marker.read_text())
                managed = metadata.get("name") == SKILL_NAME
                version = metadata.get("version")
                method = "copy"
            except (OSError, json.JSONDecodeError):
                pass
    detection = agent_detection(agent)
    return {
        "agent": agent,
        **detection,
        "scope": scope,
        "path": str(target),
        "installed": installed,
        "managed": managed,
        "method": method,
        "version": version,
    }


def install_agent_skill(agent: str, scope: str, method: str, project_root: Path | None = None):
    source = bundled_skill().resolve()
    target = agent_skill_target(agent, scope, project_root)
    status = skill_install_status(agent, scope, project_root)
    if status["installed"] and not status["managed"]:
        raise RuntimeError(f"Refusing to replace unmanaged skill: {target}")
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.exists():
        shutil.rmtree(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    selected_method = ("link" if scope == "user" else "copy") if method == "auto" else method
    if selected_method == "link":
        target.symlink_to(source, target_is_directory=True)
    else:
        shutil.copytree(source, target)
        (target / MANAGED_SKILL_MARKER).write_text(json.dumps({
            "name": SKILL_NAME,
            "version": VERSION,
            "source": str(source),
        }, indent=2) + "\n")
    return target, selected_method


def uninstall_agent_skill(agent: str, scope: str, project_root: Path | None = None):
    target = agent_skill_target(agent, scope, project_root)
    status = skill_install_status(agent, scope, project_root)
    if not status["installed"]:
        return False
    if not status["managed"]:
        raise RuntimeError(f"Refusing to remove unmanaged skill: {target}")
    if target.is_symlink() or target.is_file():
        target.unlink()
    else:
        shutil.rmtree(target)
    return True


def selected_agents(selection: str | None, *, include_all_when_empty=False):
    if selection == "all" or (selection is None and include_all_when_empty):
        return list(AGENT_EXECUTABLES)
    if selection:
        return [selection]
    agents = detected_agents()
    if not agents:
        raise RuntimeError("No supported AI assistants detected; specify an agent or use --all.")
    return agents


def confirm_agent_changes(action: str, statuses: list[dict], assume_yes: bool):
    for status in statuses:
        print(f"{action}: {status['agent']} ({status['scope']}) -> {status['path']}")
    if assume_yes:
        return
    if not sys.stdin.isatty():
        raise RuntimeError("Confirmation requires an interactive terminal; pass --yes to continue.")
    answer = input("Continue? [Y/n] " if action == "install" else "Continue? [y/N] ").strip().lower()
    if action == "install":
        return answer in {"", "y", "yes"}
    return answer in {"y", "yes"}


def manage_agent_skills(args):
    include_all = args.agent_command == "status"
    agents = selected_agents(args.agent, include_all_when_empty=include_all)
    project_root = args.project.resolve() if args.project else Path.cwd().resolve()
    statuses = [skill_install_status(agent, args.scope, project_root) for agent in agents]
    if args.agent_command == "status":
        if args.json_output:
            print(json.dumps({"skill": SKILL_NAME, "agents": statuses}, indent=2))
        else:
            for status in statuses:
                state = "managed" if status["managed"] else "unmanaged" if status["installed"] else "not installed"
                host = "host detected" if status["detected"] else "host not detected"
                cli = "CLI available" if status["cliAvailable"] else "CLI unavailable in PATH"
                print(f"{status['agent']}: {state}, {host}, {cli}, {status['path']}")
        return
    action = "install" if args.agent_command == "install" else "uninstall"
    if confirm_agent_changes(action, statuses, args.yes) is False:
        print("Cancelled.")
        return
    for agent in agents:
        if args.agent_command == "install":
            target, method = install_agent_skill(agent, args.scope, args.method, project_root)
            print(f"Installed {SKILL_NAME} for {agent} using {method}: {target}")
        elif uninstall_agent_skill(agent, args.scope, project_root):
            print(f"Removed {SKILL_NAME} for {agent}")
        else:
            print(f"No managed {SKILL_NAME} installation for {agent}")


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
        "defaultResource": "main",
        "resources": [{"path": "resources/main", "prefix": "main"}],
    }, indent=2) + "\n")
    (resource / "index.json").write_text(json.dumps({
        "manifestVersion": 1,
        "version": "0.1.0",
        "id": "main",
        "ui": {"script": "ui/bundle.js", "styles": "ui/bundle.css"},
        "queries": [],
    }, indent=2) + "\n")
    shutil.copytree(Path(__file__).resolve().parent / "starter", resource / "ui")
    print(f"Initialized Datapath project at {project}")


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
    for line in (state / "runtime.env").read_text().splitlines():
        if line.startswith("DATAPATH_GRAPHQL_PORT="):
            port = line.split("=", 1)[1]
            if port.isdecimal() and 1 <= int(port) <= 65535:
                return port
    raise RuntimeError(f"Missing or invalid port in {state / 'runtime.env'}")


class ComposeInstances(dict):
    def __init__(self):
        super().__init__()
        self.locations = {}


def discover_compose_instances():
    try:
        result = subprocess.run(
            ["docker", "compose", "ls", "--all", "--format", "json"],
            text=True,
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if result.returncode:
        return None
    try:
        payload = json.loads(result.stdout or "[]")
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, list):
        return None
    prefix = "datapath-"
    instances = ComposeInstances()
    for item in payload:
        if not isinstance(item, dict) or not str(item.get("Name", "")).startswith(prefix):
            continue
        name = item["Name"][len(prefix):]
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", name):
            continue
        instances[name] = str(item.get("Status", ""))
        locations = set()
        for path in (item.get("ConfigFiles") or "").split(","):
            candidate = Path(path)
            if candidate.name == "storage.compose.json" and candidate.parent.name == name and candidate.is_absolute():
                locations.add(candidate.parent)
        if len(locations) > 1:
            # A stopped optional service may still reference an earlier binding.
            gateway = subprocess.run([
                "docker", "ps", "--all", "--filter", f"label=com.docker.compose.project={prefix}{name}",
                "--filter", "label=com.docker.compose.service=gateway",
                "--format", '{{.Label "com.docker.compose.project.config_files"}}',
            ], capture_output=True, text=True, check=False)
            configs = {Path(p) for line in gateway.stdout.splitlines() for p in line.split(",")}
            locations = {folder for folder in locations if folder / "storage.compose.json" in configs}
            if gateway.returncode or len(locations) != 1:
                continue
        if locations:
            state = locations.pop()
            if state.parent.name == ".runtime" and ".." not in state.parts:
                instances.locations[name] = state
    return instances


def instance_configuration(compose, name):
    state = compose.locations.get(name)
    if state is None or state.is_symlink() or state.parent.is_symlink():
        raise RuntimeError(f"Cannot locate the runtime configuration for {name} in Docker Compose")
    for filename in ("storage.compose.json", "runtime.env", "instance.json"):
        path = state / filename
        if path.is_symlink() or not path.is_file():
            raise RuntimeError(f"Missing or unsafe runtime configuration for {name}: {filename}")
    current = json.loads((state / "instance.json").read_text())
    if not isinstance(current, dict) or current.get("instance") != name or not current.get("resource"):
        raise RuntimeError(f"Invalid runtime configuration for {name}")
    return state, current


def instance_state(name, command=None):
    compose = discover_compose_instances()
    if compose is None:
        raise RuntimeError("Cannot discover Datapath instances through Docker Compose")
    if name is None:
        running = sorted(key for key, status in compose.items() if "running" in status)
        if not running:
            raise SystemExit(f"No running Datapath instance was found for {command}. "
                             "Pass --instance explicitly or use datapath start.")
        if len(running) > 1:
            raise SystemExit(f"Multiple running Datapath instances were found ({', '.join(running)}). "
                             "Pass --instance explicitly.")
        name = running[0]
    if name not in compose:
        raise SystemExit(f"Unknown Datapath instance: {name}")
    state, _ = instance_configuration(compose, name)
    return state


def instance_inventory(compose):
    values = []
    for name, status in (compose or {}).items():
        value = {
            "name": name,
            "state": "running" if "running" in status else "stopped",
            "port": None,
            "project": None,
            "composeStatus": status or None,
        }
        try:
            state, current = instance_configuration(compose, name)
            port = configured_port(state)
            base = next((line.split("=", 1)[1] for line in (state / "runtime.env").read_text().splitlines()
                         if line.startswith("DATAPATH_BASE_PATH=")), "")
            value.update(resource=current["resource"], source=current.get("source"),
                         resourceStore=current.get("store"), workDir=str(state.parent.parent),
                         basePath=base or "/", port=int(port))
        except (OSError, ValueError, RuntimeError) as error:
            # Compose can retain a stopped project after its work directory disappears.
            value["diagnostic"] = str(error)
        values.append(value)
    return sorted(values, key=lambda item: (item["state"] != "running", item["name"]))


def manage_instances(args):
    compose = discover_compose_instances()
    values = instance_inventory(compose)
    if args.json_output:
        print(json.dumps({
            "dockerAvailable": compose is not None,
            "instances": values,
        }, indent=2))
        return
    if compose is None:
        raise RuntimeError("Cannot discover Datapath instances through Docker Compose")
    if not values:
        print("No Datapath instances found.")
        return
    for value in values:
        resource = value.get("resource") or "configuration unavailable"
        print(f"{value['name']}\t{value['state']}\tport={value['port'] or '?'}\t{resource}")


def manage_resources(args):
    if args.resources_command == "resolve":
        from contracts.resource_graph import resolve_graph
        try:
            graph = resolve_graph(args.catalog, args.root)
        except (ValueError, OSError) as error:
            if not args.json_output:
                raise
            print(json.dumps({"error": str(error)}))
            raise SystemExit(1)
        if args.json_output:
            print(json.dumps(graph, indent=2))
        else:
            print(f"Root: {graph['root']}")
            for item in graph["resources"]:
                print(f"{item['id']} {item['version']}\t{item['path']}")
            for warning in graph.get("warnings", []):
                print(f"WARNING {warning['code']}: {warning['message']}")
        return

    project = resolve_project(args.project or default_project())
    editor = ProjectResources(project)
    if args.resources_command == "list":
        resources = editor.resources()
        manifest = editor.read()
        if args.json_output:
            print(json.dumps({
                "project": str(project),
                "defaultResource": manifest["defaultResource"],
                "resources": resources,
            }, indent=2))
            return
        for resource in resources:
            marker = "default" if resource["isDefault"] else ""
            print(f"{resource['id']}\t{resource['prefix']}\t{resource['path']}\t{marker}".rstrip())
        return
    if args.resources_command == "show":
        resource = editor.show(args.resource_id)
        if args.json_output:
            print(json.dumps(resource, indent=2))
        else:
            print(f"{resource['id']}\t{resource['prefix']}\t{resource['path']}")
        return
    if args.resources_command == "add":
        resource = editor.add(args.path, args.prefix)
        if args.json_output:
            print(json.dumps(resource, indent=2))
        else:
            print(f"Added resource {resource['id']} with prefix {resource['prefix']}")
        return
    if args.resources_command == "remove":
        resource = editor.remove(args.resource_id)
        if args.json_output:
            print(json.dumps(resource, indent=2))
        else:
            print(f"Removed resource {resource['id']} from project manifest")
        return
    if args.resources_command == "prefix":
        resource = editor.set_prefix(args.resource_id, args.prefix)
        if args.json_output:
            print(json.dumps(resource, indent=2))
        else:
            print(f"Resource {resource['id']} now uses prefix {resource['prefix']}")
        return
    resource = editor.set_default(args.resource_id)
    if args.json_output:
        print(json.dumps(resource, indent=2))
    else:
        print(f"Default resource is now {resource['id']}")


def launch(args, manager):
    source = args.resource.expanduser().resolve()
    work = args.work_dir.expanduser()
    if work.is_symlink():
        raise ValueError("Expected a working directory without symbolic links")
    work = work.resolve()
    store = args.resource_store.expanduser().resolve()
    report, root = validate_application(source, store)
    print_report(report)
    if report.errors:
        raise SystemExit(1)
    name = args.instance or root
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", name):
        raise ValueError("Invalid instance name")
    state = work / ".runtime" / name
    compose = discover_compose_instances()
    if compose is None:
        raise RuntimeError("Cannot verify the active instance with Docker")
    running = "running" in compose.get(name, "")
    if running:
        registered, _ = instance_configuration(compose, name)
        if registered != state:
            raise RuntimeError("Stop the existing instance before changing its working directory")
    command = [sys.executable, str(manager), "start", "--resource", str(source),
               "--instance", name, "--state", str(state), "--base-path", args.base_path,
               "--port", str(args.port), "--resource-store", str(store)]
    if running:
        command.append("--running")
    if args.build_images or args.command == "dev":
        command.append("--build-images")
    elif args.pull_images:
        command.append("--pull-images")
    environment = os.environ.copy()
    environment.setdefault("DATAPATH_VERSION", "dev" if development_checkout() else VERSION)
    run_checked(command, env=environment)
    if args.command == "dev":
        environment["DATAPATH_GRAPHQL"] = "http://127.0.0.1:" + configured_port(state) + args.base_path.rstrip("/")
        try:
            run_checked(["pnpm", "--dir", str(RUNTIME / "frontend"), "--filter",
                         "@datapath/web", "exec", "vite"], env=environment)
        except KeyboardInterrupt:
            pass
        finally:
            run_checked([sys.executable, str(manager), "stop", "--state", str(state), "--instance", name])


def main():
    parser = argparse.ArgumentParser(prog="datapath", description=(
        "Run without a command for interactive startup. Launch requires --resource, "
        "--resource-store, --work-dir and --port."
    ))
    parser.add_argument("--version", action="version", version=f"datapath {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)
    import management_client
    management_client.register(commands)
    import connector_manager
    connector_manager.register(commands)
    init_parser = commands.add_parser("init", help="Create a minimal .datapath project")
    init_parser.add_argument("directory", nargs="?", type=Path, default=Path.cwd())
    validate_parser = commands.add_parser("validate", help="Check the application and exact dependency versions")
    check = validate_parser.add_mutually_exclusive_group(required=True)
    check.add_argument("--resource", type=Path)
    validate_parser.add_argument("--resource-store", type=Path)
    check.add_argument("--project", type=Path, help="Check an archived project offline")
    validate_parser.add_argument("--json", action="store_true", dest="json_output")
    instances_parser = commands.add_parser("instances", help="Inspect Datapath runtime instances")
    instances_commands = instances_parser.add_subparsers(dest="instances_command", required=True)
    instances_list = instances_commands.add_parser("list", help="List running and stopped instances")
    instances_list.add_argument("--json", action="store_true", dest="json_output")
    resources_parser = commands.add_parser("resources", help="Resolve a local catalog or edit project resources")
    resources_commands = resources_parser.add_subparsers(dest="resources_command", required=True)
    resolve = resources_commands.add_parser("resolve", help="Check exact dependencies and DuckDB schemas offline")
    resolve.add_argument("--catalog", type=Path, required=True, help="Directory containing */index.json")
    resolve.add_argument("--root", required=True, help="Root resource ID")
    resolve.add_argument("--json", action="store_true", dest="json_output")
    resources_list = resources_commands.add_parser("list", help="List project resources")
    resources_show = resources_commands.add_parser("show", help="Show one project resource")
    resources_show.add_argument("resource_id")
    resources_add = resources_commands.add_parser("add", help="Add a resource to the project")
    resources_add.add_argument("path", type=Path)
    resources_add.add_argument("--prefix", required=True)
    resources_remove = resources_commands.add_parser("remove", help="Remove a resource from the project")
    resources_remove.add_argument("resource_id")
    resources_prefix = resources_commands.add_parser("prefix", help="Change a resource URL prefix")
    resources_prefix.add_argument("resource_id")
    resources_prefix.add_argument("prefix")
    resources_default = resources_commands.add_parser("default", help="Select the default resource")
    resources_default.add_argument("resource_id")
    for resources_command in (
        resources_list, resources_show, resources_add, resources_remove,
        resources_prefix, resources_default,
    ):
        resources_command.add_argument("--project", type=Path)
        resources_command.add_argument("--json", action="store_true", dest="json_output")
    agent_parser = commands.add_parser("agent", help="Install Datapath guidance for AI assistants")
    agent_commands = agent_parser.add_subparsers(dest="agent_command", required=True)
    agent_choices = [*AGENT_EXECUTABLES, "all"]
    agent_status = agent_commands.add_parser("status", help="Show AI assistant integrations")
    agent_status.add_argument("agent", nargs="?", choices=agent_choices)
    agent_status.add_argument("--scope", choices=["user", "project"], default="user")
    agent_status.add_argument("--project", type=Path)
    agent_status.add_argument("--json", action="store_true", dest="json_output")
    agent_install = agent_commands.add_parser("install", help="Install the bundled Datapath skill")
    agent_install.add_argument("agent", nargs="?", choices=agent_choices)
    agent_install.add_argument("--scope", choices=["user", "project"], default="user")
    agent_install.add_argument("--project", type=Path)
    agent_install.add_argument("--method", choices=["auto", "link", "copy"], default="auto")
    agent_install.add_argument("--yes", action="store_true")
    agent_uninstall = agent_commands.add_parser("uninstall", help="Remove a CLI-managed Datapath skill")
    agent_uninstall.add_argument("agent", nargs="?", choices=agent_choices)
    agent_uninstall.add_argument("--scope", choices=["user", "project"], default="user")
    agent_uninstall.add_argument("--project", type=Path)
    agent_uninstall.add_argument("--yes", action="store_true")
    for command in ("start", "restart", "dev", "stop", "status"):
        runtime_parser = commands.add_parser(command, help=f"{command.title()} a Datapath runtime instance")
        runtime_parser.add_argument("--instance")
        if command in {"start", "restart", "dev"}:
            runtime_parser.add_argument("--resource", type=Path, help="Required root resource directory")
            runtime_parser.add_argument("--work-dir", type=Path, help="Required data and state directory")
            runtime_parser.add_argument("--port", type=int, help="Required gateway port (1-65535)")
            runtime_parser.add_argument("--resource-store", type=Path, help="Required store with ID/version directories")
            runtime_parser.add_argument("--base-path", help="Gateway mount such as /apps/news")
            image_mode = runtime_parser.add_mutually_exclusive_group()
            image_mode.add_argument(
                "--build-images", action="store_true",
                help="Rebuild Datapath images before starting",
            )
            image_mode.add_argument(
                "--pull-images", action="store_true",
                help="Pull Datapath images before starting",
            )
        if command == "status":
            runtime_parser.add_argument("--json", action="store_true", dest="json_output")
    logs_parser = commands.add_parser("logs", help="Show runtime service logs")
    logs_parser.add_argument("service", nargs="?", choices=["form-api", "sqlite-connector", "duckdb-connector", "engine", "gateway"])
    logs_parser.add_argument("--follow", action="store_true")
    logs_parser.add_argument("--tail", type=int, default=200)
    logs_parser.add_argument("--instance")
    config_parser = commands.add_parser("config", help="Read or update instance configuration")
    config_commands = config_parser.add_subparsers(dest="config_command", required=True)
    config_get = config_commands.add_parser("get")
    config_get.add_argument("key", choices=["port"])
    config_get.add_argument("--instance")
    config_set = config_commands.add_parser("set")
    config_set.add_argument("key", choices=["port"])
    config_set.add_argument("value", type=int)
    config_set.add_argument("--instance")
    argv = sys.argv[1:]
    if not argv or (argv[0].startswith("-") and argv[0] not in {"-h", "--help", "--version"}):
        argv = ["start", *argv]
    args = parser.parse_args(argv)
    if args.command in {"start", "restart", "dev"}:
        fields = {"resource": Path, "resource_store": Path, "work_dir": Path, "port": int}
        missing = [key for key in fields if getattr(args, key) is None]
        if sys.stdin.isatty():
            try:
                for key in missing:
                    label = "--" + key.replace("_", "-")
                    raw = input(label + " > ").strip()
                    if not raw:
                        parser.error(f"{label} is required")
                    setattr(args, key, fields[key](raw))
                if args.instance is None:
                    args.instance = input("--instance [resource ID] > ").strip() or None
                if args.base_path is None:
                    args.base_path = input("--base-path [/] > ").strip() or "/"
            except (EOFError, KeyboardInterrupt):
                parser.error("Launch cancelled")
        elif missing:
            parser.error("Required launch arguments: " + ", ".join("--" + k.replace("_", "-") for k in missing))
        if not 1 <= args.port <= 65535:
            parser.error("--port must be between 1 and 65535")
        args.base_path = args.base_path or "/"
    if args.command == "connectors":
        if args.instance:
            if args.work_dir or args.resource_id:
                parser.error("Choose an existing --instance or supply --work-dir and --resource-id")
            state = instance_state(args.instance)
            args.resource_id = json.loads((state / "instance.json").read_text())["resource"]
            args.work_dir = state.parent.parent
        if not args.work_dir or not re.fullmatch(r"[a-z][a-z0-9_]*", args.resource_id or ""):
            parser.error("Expected --work-dir and --resource-id")
        folder = args.work_dir.expanduser().resolve() / ".runtime-data" / args.resource_id
        if folder.is_symlink() or folder.parent.is_symlink():
            parser.error("Invalid connector directory")
        return connector_manager.run(args, folder)

    if args.command == "manage":
        return management_client.run(args, instance_state, configured_port)
    if args.command == "init":
        init_project(args.directory)
        return
    if args.command == "resources":
        manage_resources(args)
        return
    if args.command == "instances":
        manage_instances(args)
        return
    if args.command == "agent":
        manage_agent_skills(args)
        return
    if args.command == "validate":
        if args.resource is not None:
            if args.resource_store is None:
                parser.error("Resource validation requires --resource-store")
            report, _ = validate_application(args.resource.expanduser(), args.resource_store.expanduser().resolve())
        else:
            report = validate_project(resolve_project(args.project))
        print_report(report, args.json_output)
        if report.errors:
            raise SystemExit(1)
        return

    manage = RUNTIME / "data/scripts/manage.py"
    if args.command in {"start", "restart", "dev"}:
        return launch(args, manage)
    state = instance_state(args.instance, args.command)
    args.instance = state.name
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

    if args.command in {"stop", "status"}:
        if args.command == "stop":
            stop_source_watcher(state, args.instance)
        command = [
            sys.executable, str(manage), args.command,
            "--state", str(state),
            "--instance", args.instance,
        ]
        if args.command == "status" and args.json_output:
            command.append("--json")
        if args.command == "status":
            result = subprocess.run(command)
            if not args.json_output:
                status = "running" if watcher_pid(state) else "stopped"
                print(f"Source watcher: {status}")
            if result.returncode:
                raise SystemExit(result.returncode)
            return
        run_checked(command)
        return


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError) as error:
        print(f"ERROR DP900: {error}", file=sys.stderr)
        raise SystemExit(1)
