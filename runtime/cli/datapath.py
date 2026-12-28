#!/usr/bin/env python3
"""Datapath project CLI."""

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
import time

from validation import validate_project
from project_binding import ProjectBinding, resolve_project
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


def start_source_watcher(state: Path, instance: str, manage: Path):
    binding = ProjectBinding(state).read()
    if binding is None or not binding["watch"] or watcher_pid(state):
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


def discover_compose_instances():
    try:
        result = subprocess.run(
            ["docker", "compose", "ls", "--format", "json"],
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
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, list):
        return None
    prefix = "datapath-"
    return {
        item["Name"][len(prefix):]: str(item.get("Status", ""))
        for item in payload
        if isinstance(item, dict)
        and isinstance(item.get("Name"), str)
        and item["Name"].startswith(prefix)
    }


def discover_running_instances():
    instances = discover_compose_instances()
    if instances is None:
        return None
    return sorted(
        name for name, status in instances.items() if status.startswith("running")
    )


def discover_running_instance():
    instances = discover_running_instances()
    return instances[0] if instances is not None and len(instances) == 1 else None


def resolve_runtime_instance(explicit_instance, command):
    if explicit_instance is not None:
        if command in {"start", "dev"}:
            return explicit_instance
        state_exists = (data_home() / "instances" / explicit_instance).is_dir()
        if state_exists:
            return explicit_instance
        instances = discover_running_instances()
        if instances is None or explicit_instance in instances:
            return explicit_instance
        raise SystemExit(f"Unknown Datapath instance: {explicit_instance}")
    instances = discover_running_instances()
    if instances is None:
        raise SystemExit(
            "Cannot discover running Datapath instances; pass --instance explicitly."
        )
    if not instances and command in {"start", "dev"}:
        return "local"
    if not instances:
        raise SystemExit(
            f"No running Datapath instance was found for {command}; "
            "pass --instance explicitly or use datapath start."
        )
    if len(instances) > 1:
        names = ", ".join(instances)
        raise SystemExit(
            f"Multiple running Datapath instances were found ({names}); "
            "pass --instance explicitly."
        )
    return instances[0]


def instance_inventory(compose):
    instances_root = data_home() / "instances"
    names = set(compose or {})
    if instances_root.is_dir():
        names.update(
            path.name for path in instances_root.iterdir()
            if path.is_dir() and not path.name.startswith(".")
        )
    values = []
    for name in names:
        state = instances_root / name
        status = (compose or {}).get(name, "")
        if compose is None:
            runtime_state = "unknown"
        elif status.startswith("running"):
            runtime_state = "running"
        else:
            runtime_state = "stopped"
        port = configured_port(state)
        binding = ProjectBinding(state).read() if (state / "project-binding.json").exists() else None
        values.append({
            "name": name,
            "state": runtime_state,
            "port": int(port),
            "project": binding["path"] if binding else None,
            "composeStatus": status or None,
        })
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
    if not values:
        print("No Datapath instances found.")
        return
    for value in values:
        project = value["project"] or "unbound"
        print(f"{value['name']}\t{value['state']}\tport={value['port']}\t{project}")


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


def main():
    parser = argparse.ArgumentParser(prog="datapath")
    parser.add_argument("--version", action="version", version=f"datapath {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)
    import management_client
    management_client.register(commands)
    import connector_manager
    connector_manager.register(commands)
    init_parser = commands.add_parser("init", help="Create a minimal .datapath project")
    init_parser.add_argument("directory", nargs="?", type=Path, default=Path.cwd())
    validate_parser = commands.add_parser("validate", help="Validate an entire project")
    validate_parser.add_argument("--project", type=Path)
    validate_parser.add_argument("--json", action="store_true", dest="json_output")
    dev_parser = commands.add_parser("dev", help="Validate and run data plus frontend runtimes")
    dev_parser.add_argument("--project", type=Path)
    dev_parser.add_argument("--instance")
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
    for command in ("start", "restart", "stop", "status"):
        runtime_parser = commands.add_parser(command, help=f"{command.title()} a Datapath runtime instance")
        runtime_parser.add_argument("--project", type=Path)
        runtime_parser.add_argument("--instance")
        if command in {"start", "restart"}:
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
    args = parser.parse_args()
    if args.command == "connectors":
        return connector_manager.run(args, instance_state(args.instance))

    if args.command == "manage":
        return management_client.run(args, instance_state, configured_port, stop_source_watcher, watcher_pid)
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
        project = resolve_project(args.project or default_project())
        report = validate_project(project)
        print_report(report, args.json_output)
        if report.errors:
            raise SystemExit(1)
        return

    manage = RUNTIME / "data/scripts/manage.py"
    args.instance = resolve_runtime_instance(args.instance, args.command)
    state = instance_state(args.instance)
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

    binding = ProjectBinding(state)
    explicit_project = getattr(args, "project", None)
    bind_project = False
    if args.command in {"start", "restart"}:
        if explicit_project is not None:
            project = resolve_project(explicit_project)
            current_binding = binding.read()
            if current_binding is not None and Path(current_binding["path"]) != project:
                binding.bind(project, watch=True)
            bind_project = current_binding is None
        elif binding.read() is not None:
            project = binding.project()
        else:
            project = resolve_project(default_project())
            bind_project = True
    else:
        project = (explicit_project or default_project()).resolve()
    if args.command in {"stop", "status"}:
        if args.command == "stop":
            stop_source_watcher(state, args.instance)
        command = [
            sys.executable, str(manage), args.command,
            "--project", str(project), "--state", str(state),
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
    if args.command in {"start", "restart"}:
        environment = os.environ.copy()
        environment.setdefault("DATAPATH_VERSION", "dev" if development_checkout() else VERSION)
        report = validate_project(project)
        print_report(report)
        if report.errors:
            raise SystemExit(1)
        if bind_project:
            binding.bind(project, watch=True)
        if args.command == "restart":
            stop_source_watcher(state, args.instance)
        command = [
            sys.executable, str(manage), "start",
            "--state", str(state),
            "--instance", args.instance,
        ]
        if args.build_images:
            command.append("--build-images")
        elif args.pull_images:
            command.append("--pull-images")
        command.extend(["--project", str(project)])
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

    run_checked([
        sys.executable, str(manage), "start", "--project", str(project),
        "--state", str(state), "--instance", args.instance, "--build-images",
    ])
    environment = os.environ.copy()
    environment["DATAPATH_PROJECT"] = str(project)
    environment["DATAPATH_PYTHON"] = sys.executable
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
