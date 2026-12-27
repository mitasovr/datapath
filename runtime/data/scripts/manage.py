#!/usr/bin/env python3
"""Compile resources and manage the shared local data runtime."""

import argparse
import fcntl
import os
import json
import re
import secrets
import shutil
import socket
import sqlite3
from contextlib import closing
import subprocess
import sys
import time
import tempfile
from pathlib import Path
from typing import NamedTuple
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dbt_storage import deploy_resource


RUNTIME = Path(__file__).resolve().parents[1]
REPOSITORY = RUNTIME.parents[1]
LOCAL_IMAGE_SERVICES = ["form-api", "sqlite-connector", "gateway"]
EXPECTED_RUNTIME_SERVICES = [
    "engine",
    "form-api",
    "sqlite-connector",
    "gateway",
]
STATUS_EXIT_CODES = {"running": 0, "degraded": 1, "unknown": 2, "stopped": 3}


def duckdb_services(state):
    return ["duckdb-connector"] if (state / "compiled/duckdb").is_dir() else []


def run(command, *, capture=False, environment=None):
    result = subprocess.run(
        command, cwd=RUNTIME, text=True, capture_output=capture, env=environment
    )
    if result.returncode:
        if capture and result.stderr:
            print(result.stderr, file=sys.stderr)
        raise RuntimeError(f"Command failed: {command[0]} exited with {result.returncode}")
    return result.stdout if capture else None


def assigned_instance_ports(state):
    ports = set()
    if not state.parent.is_dir():
        return ports
    for sibling_env in state.parent.glob("*/runtime.env"):
        if sibling_env == state / "runtime.env":
            continue
        try:
            ports.add(int(environment_values(sibling_env)["DATAPATH_GRAPHQL_PORT"]))
        except (KeyError, OSError, ValueError):
            continue
    return ports


def ensure_environment(state, env_file):
    state.mkdir(parents=True, exist_ok=True)
    if env_file.exists():
        return
    requested_port = os.environ.get("DATAPATH_GRAPHQL_PORT")
    assigned_ports = assigned_instance_ports(state)
    if requested_port is None:
        for _ in range(100):
            port = available_port()
            if port not in assigned_ports:
                break
        else:
            raise RuntimeError("Cannot allocate a unique Datapath runtime port")
    else:
        port = int(requested_port)
        if not 1 <= port <= 65535:
            raise ValueError("Port must be between 1 and 65535")
        if port in assigned_ports or not port_available(port):
            raise ValueError(f"Port {port} is already in use")
    env_file.write_text(
        "DATAPATH_GRAPHQL_PORT=" + str(port) + "\n"
    )
    env_file.chmod(0o600)


def compose_command(env_file, instance):
    command = [
        "docker", "compose", "--project-name", f"datapath-{instance}",
        "--env-file", str(env_file), "-f", str(RUNTIME / "compose.yaml")
    ]
    if duckdb_services(env_file.parent):
        command.extend(["--profile", "duckdb"])
    storage_override = env_file.parent / "storage.compose.json"
    if storage_override.is_file():
        command.extend(["-f", str(storage_override)])
    return command


def resolve_data_path(project: Path, value: str) -> Path:
    declared = Path(value).expanduser()
    return declared.resolve() if declared.is_absolute() else (project / declared).resolve()


def resource_data_roots(project: Path, state: Path) -> dict[str, Path]:
    project = project.resolve()
    manifest = json.loads((project / "project.json").read_text())
    project_id = manifest.get("id")
    if not isinstance(project_id, str) or not project_id:
        raise ValueError("Project manifest requires an id")
    project_data = manifest.get("data")
    if isinstance(project_data, dict) and isinstance(project_data.get("path"), str):
        default_root = resolve_data_path(project, project_data["path"])
    else:
        default_root = (state.parent.parent / "projects" / project_id / "data").resolve()
    roots = {}
    for entry in manifest.get("resources", []):
        declared = Path(entry["path"])
        resource = declared.resolve() if declared.is_absolute() else (project / declared).resolve()
        resource_manifest = json.loads((resource / "index.json").read_text())
        resource_id = resource_manifest.get("id")
        if not isinstance(resource_id, str) or not resource_id:
            raise ValueError(f"Resource at {resource} requires an id")
        resource_data = entry.get("data")
        if isinstance(resource_data, dict) and isinstance(resource_data.get("path"), str):
            root = resolve_data_path(project, resource_data["path"])
        else:
            root = default_root / resource_id
        roots[resource_id] = root.resolve()
    return roots


def journal_directory(root, filename):
    directory = root / "duckdb"
    db = directory / filename
    if (directory.is_symlink() or db.resolve().parent != directory.resolve()
            or any(path.is_symlink() for path in (db, directory / ".lock", Path(str(db) + ".wal")))):
        raise ValueError(f"Invalid managed DuckDB path in {root}")
    return directory


def managed_duckdb(spec):
    if "manifest" in spec["storage"]:
        raise ValueError("Invalid DuckDB storage. Use restConnections and restMounts.")
    return spec.get("managed", False)



def deploy_duckdb(project, state, overrides, environment):
    """Build against a closed copy. Publish only after every dbt model succeeds."""
    registry = state / "compiled/duckdb"
    for model in sorted(registry.glob("*.json")):
        resource = model.stem
        spec = json.loads(model.read_text())
        storage = spec["storage"]
        if not managed_duckdb(spec):
            continue
        roots = resource_data_roots(project, state)
        roots.update(overrides or {})
        directory = journal_directory(roots[resource], storage["path"])
        database = directory / storage["path"]
        image = f"{environment.get('DATAPATH_IMAGE_NAMESPACE') or 'datapathproject'}/datapath-duckdb-connector:{environment.get('DATAPATH_VERSION') or 'dev'}"
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory(dir=directory) as staging, \
                (directory / ".lock").open("a") as lock:
            # Snapshot changed declarations even if Docker Desktop still has the old registry mounted.
            rest_env = []
            if spec.get("rest"):
                (Path(work) / "mounts.json").write_text(json.dumps({"rest": spec["rest"]}))
                rest_env = ["-e", "REST_MOUNTS=/resource/mounts.json"]
            shutil.copytree(state / "compiled/duckdb-dbt" / resource / "dbt", Path(work) / "dbt")
            staged = Path(staging) / database.name
            fcntl.flock(lock, fcntl.LOCK_EX)
            if Path(str(database) + ".wal").exists():
                raise ValueError(f"Uncheckpointed DuckDB file: {database}")
            if database.exists():
                shutil.copyfile(database, staged)
            run(["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
                 "--user", f"{os.getuid()}:{os.getgid()}",
                 "-v", f"{staging}:/db", "-v", f"{work}:/resource:ro",
                 *rest_env, image,
                 "python3", "/app/scripts/dbt_storage.py", "/db/" + database.name], environment=environment)
            if staged.is_symlink() or not staged.is_file() or Path(str(staged) + ".wal").exists():
                raise ValueError(f"Expected a checkpointed DuckDB file: {database}")
            os.replace(staged, database)


def private_connection_mounts(project, state, roots):
    mounts = []
    for resource_id, root in roots.items():
        registry = state / "compiled/duckdb" / (resource_id + ".json")
        directory = root / "rest-connections"
        if directory.is_symlink() or "rest-connections" in root.resolve().parts:
            raise ValueError("Reserved REST connection path")
        if not registry.is_file():
            if directory.exists():
                raise ValueError("Cannot expose a REST connection directory to SQLite")
            continue
        spec = json.loads(registry.read_text())
        if not spec.get("rest"):
            continue
        if not managed_duckdb(spec):
            raise ValueError("REST mounts require a managed DuckDB")
        private = directory.resolve()
        if private.is_relative_to(state.resolve()) or private.is_relative_to(project.resolve()):
            raise ValueError("REST connection data must be outside runtime and resource definitions")
        manifest = project / "project.json"
        if manifest.is_file():
            for item in json.loads(manifest.read_text())["resources"]:
                source = (project / item["path"]).resolve()
                if private.is_relative_to(source) or source.is_relative_to(private):
                    raise ValueError("REST connection directory overlaps a resource package")
        for other, path in roots.items():
            if other != resource_id and (private.is_relative_to(path.resolve()) or path.resolve().is_relative_to(private)):
                raise ValueError(f"REST connection directory overlaps {other}")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = directory.lstat()
        if info.st_uid != os.getuid() or info.st_mode & 0o777 != 0o700:
            raise ValueError("Unsafe REST connection directory permissions")
        mounts.append({"type":"bind", "source":str(directory), "target":f"/grants/{resource_id}"})
    return mounts


def setup_services_for_status(state):
    override = state / "storage.compose.json"
    if override.is_file() and "rest-setup" in json.loads(override.read_text())["services"]:
        return ["rest-setup"]
    return []


def setup_services(state, mounts):
    if not mounts:
        return {}
    return {
        "gateway": {"depends_on":{"rest-setup":{"condition":"service_healthy"}}},
        "rest-setup": {
            "image": "${DATAPATH_IMAGE_NAMESPACE:-datapathproject}/datapath-duckdb-connector:${DATAPATH_VERSION:-dev}",
            "command": ["/app/bin/rest_setup"],
            "user": f"{os.getuid()}:{os.getgid()}",
            "networks": ["ingress"],
            "read_only": True,
            "volumes": [
                {"type":"bind","source":str(state / "compiled/duckdb"),"target":"/registry","read_only":True},
                *mounts,
            ],
            "healthcheck": {
                "test":["CMD","wget","-q","-O","/dev/null","http://127.0.0.1:3000/healthz"],
                "interval":"2s","timeout":"2s","retries":30,
            },
        },
    }


def configure_resource_storage(project: Path, state: Path, overrides=None) -> Path:
    roots = resource_data_roots(project, state)
    roots.update(overrides or {})
    volumes = []
    grants = private_connection_mounts(project, state, roots)
    duckdb_volumes = [dict(mount, read_only=True) for mount in grants]
    managed = False
    for resource_id, root in sorted(roots.items()):
        registry = state / "compiled/duckdb" / (resource_id + ".json")
        if registry.is_file():
            spec = json.loads(registry.read_text())
            storage = spec["storage"]
            if managed_duckdb(spec):
                directory = journal_directory(root, storage["path"])
                for other, other_root in roots.items():
                    if other != resource_id and (directory.is_relative_to(other_root) or other_root.is_relative_to(directory)):
                        raise ValueError(f"Managed DuckDB directory overlaps {other}")
                directory.mkdir(parents=True, exist_ok=True)
                managed = True
                duckdb_volumes.append({"type": "bind", "source": str(directory),
                                       "target": f"/databases/{resource_id}"})
            elif "path" in storage:
                path = root / storage["path"]
                if path.resolve().parent != root.resolve() or path.is_symlink() or not path.is_file():
                    raise ValueError(f"Expected an existing DuckDB file in {root}")
                duckdb_volumes.append({"type":"bind", "source":str(path),
                                       "target":f"/databases/{resource_id}.duckdb", "read_only":True})
            continue
        root.mkdir(parents=True, exist_ok=True)
        volumes.append({
            "type": "bind",
            "source": str(root),
            "target": f"/data/{resource_id}",
        })
    override = state / "storage.compose.json"
    override.parent.mkdir(parents=True, exist_ok=True)
    form = {"volumes": list(volumes)}
    owner = {}
    if managed:
        # Keep the bearer out of the Compose document, registry and resource packages.
        token = state / "duckdb-service.token"
        if not token.exists():
            with os.fdopen(os.open(token, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as output:
                output.write(secrets.token_hex(32))
        info = token.lstat()
        if (token.is_symlink() or not token.is_file() or info.st_uid != os.getuid()
                or info.st_mode & 0o777 != 0o600 or info.st_size != 64
                or not re.fullmatch(rb"[0-9a-fA-F]{64}", token.read_bytes())):
            raise ValueError("Invalid DuckDB service token or unsafe file permissions")
        target = "/run/secrets/duckdb-token"
        mount = {"type":"bind", "source":str(token), "target":target, "read_only":True}
        form["volumes"].append(mount)
        form["depends_on"] = {"duckdb-connector":{"condition":"service_healthy"}}
        form["environment"] = {"DUCKDB_TOKEN_FILE":target, "DUCKDB_SERVICE_URL":"http://duckdb-connector:3000"}
        duckdb_volumes.append(mount)
        owner = {"user":f"{os.getuid()}:{os.getgid()}", "environment":{"DUCKDB_TOKEN_FILE":target}}
    temporary = override.with_suffix(".json.tmp")
    temporary.write_text(json.dumps({
        # Remember a live reader for retirement without declaring an empty
        # service in the storage override used by older Compose projects.
        "x-datapath-duckdb": bool(duckdb_services(state)),
        "services": {
            **setup_services(state, grants),
            "form-api": form,
            "sqlite-connector": {"volumes": volumes},
            **({"duckdb-connector": {
                "image": "${DATAPATH_IMAGE_NAMESPACE:-datapathproject}/datapath-duckdb-connector:${DATAPATH_VERSION:-dev}",
                # Older CLI versions lack the base service and its profile.
                **({} if managed else {"profiles": ["duckdb"]}),
                "volumes": duckdb_volumes, **owner,
            }} if duckdb_volumes else {}),
        },
    }, indent=2) + "\n")
    temporary.replace(override)
    return override


def environment_values(env_file):
    values = {}
    for line in env_file.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def set_environment_value(env_file, key, value):
    values = environment_values(env_file)
    values[key] = str(value)
    temporary = env_file.with_suffix(".env.tmp")
    temporary.write_text("".join(f"{name}={item}\n" for name, item in values.items()))
    temporary.replace(env_file)
    env_file.chmod(0o600)


def available_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def port_available(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def configure_port(state, port):
    if not 1 <= port <= 65535:
        raise ValueError("Port must be between 1 and 65535")
    env_file = state / "runtime.env"
    ensure_environment(state, env_file)
    current = int(environment_values(env_file)["DATAPATH_GRAPHQL_PORT"])
    if port != current and (
        port in assigned_instance_ports(state) or not port_available(port)
    ):
        raise ValueError(f"Port {port} is already in use")
    set_environment_value(env_file, "DATAPATH_GRAPHQL_PORT", port)
    return env_file


def runtime_context(state, instance):
    env_file = state / "runtime.env"
    ensure_environment(state, env_file)
    environment = os.environ.copy()
    environment["DATAPATH_STATE_DIR"] = str(state)
    return env_file, environment, compose_command(env_file, instance)


def observe_compose(compose, environment):
    try:
        result = subprocess.run(
            compose + ["ps", "--format", "json"],
            cwd=RUNTIME,
            text=True,
            capture_output=True,
            env=environment,
            check=False,
        )
    except OSError as error:
        return {"available": False, "services": [], "diagnostic": str(error)}
    if result.returncode:
        diagnostic = (result.stderr or result.stdout or "Docker Compose status failed").strip()
        return {"available": False, "services": [], "diagnostic": diagnostic}
    output = result.stdout.strip()
    try:
        if not output:
            payload = []
        else:
            try:
                payload = json.loads(output)
            except json.JSONDecodeError:
                payload = [json.loads(line) for line in output.splitlines() if line.strip()]
        if isinstance(payload, dict):
            payload = [payload]
        if not isinstance(payload, list) or not all(isinstance(item, dict) for item in payload):
            raise ValueError("expected JSON service objects")
    except (json.JSONDecodeError, ValueError) as error:
        return {
            "available": False,
            "services": [],
            "diagnostic": f"Docker Compose returned invalid JSON: {error}",
        }
    services = [
        {
            "service": str(item.get("Service", "")),
            "state": str(item.get("State", "")).lower(),
            "health": str(item.get("Health", "")).lower(),
        }
        for item in payload
        if item.get("Service")
    ]
    return {"available": True, "services": services, "diagnostic": None}


def probe_gateway(endpoint, timeout=2):
    request = Request(
        endpoint.rstrip("/") + "/graphql",
        data=json.dumps({"query": "query { __typename }"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read()
    except HTTPError as error:
        return {
            "reachable": True,
            "healthy": False,
            "diagnostic": f"GraphQL health check returned HTTP {error.code}",
        }
    except TimeoutError:
        return {
            "reachable": None,
            "healthy": None,
            "diagnostic": "GraphQL health check timed out",
        }
    except URLError as error:
        if isinstance(error.reason, (TimeoutError, socket.timeout)):
            return {
                "reachable": None,
                "healthy": None,
                "diagnostic": "GraphQL health check timed out",
            }
        return {
            "reachable": False,
            "healthy": False,
            "diagnostic": f"GraphQL endpoint is unreachable: {error.reason}",
        }
    except OSError as error:
        return {
            "reachable": False,
            "healthy": False,
            "diagnostic": f"GraphQL endpoint is unreachable: {error}",
        }
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        return {
            "reachable": True,
            "healthy": False,
            "diagnostic": f"GraphQL health response contains invalid JSON: {error}",
        }
    typename = payload.get("data", {}).get("__typename") if isinstance(payload, dict) else None
    has_errors = payload.get("errors") if isinstance(payload, dict) else True
    if has_errors:
        return {"reachable": True, "healthy": False, "diagnostic": "GraphQL health check returned errors"}
    if not typename:
        return {
            "reachable": True,
            "healthy": False,
            "diagnostic": "GraphQL health response is missing data.__typename",
        }
    return {"reachable": True, "healthy": True, "diagnostic": None}


def classify_runtime_status(instance, endpoint, compose, gateway, extra=()):
    expected = [*EXPECTED_RUNTIME_SERVICES, *extra]
    services = compose["services"]
    observed = {service["service"]: service for service in services}
    missing = [service for service in expected if service not in observed]
    unhealthy = [
        service["service"]
        for service in services
        if service["service"] in expected
        and (service["state"] != "running" or service["health"] in {"starting", "unhealthy"})
    ]
    diagnostics = []
    if compose.get("diagnostic"):
        diagnostics.append(compose["diagnostic"])
    if gateway.get("diagnostic"):
        diagnostics.append(gateway["diagnostic"])
    if compose["available"] and missing:
        diagnostics.append("Missing runtime services: " + ", ".join(missing))
    if unhealthy:
        diagnostics.append("Unhealthy runtime services: " + ", ".join(unhealthy))

    compose_healthy = compose["available"] and not missing and not unhealthy
    if gateway["healthy"] is True and compose_healthy:
        state = "running"
    elif gateway["reachable"] is True:
        state = "degraded"
    elif gateway["reachable"] is False and compose["available"] and not services:
        state = "stopped"
    elif gateway["reachable"] is None and not compose["available"]:
        state = "unknown"
    elif compose_healthy or services:
        state = "degraded"
    else:
        state = "unknown"

    recommended_action = {"running": "none", "stopped": "start"}.get(state, "investigate")
    return {
        "instance": instance,
        "state": state,
        "endpoint": endpoint,
        "endpoint_reachable": gateway["reachable"],
        "endpoint_healthy": gateway["healthy"],
        "services": services,
        "docker_available": compose["available"],
        "diagnostics": diagnostics,
        "recommended_action": recommended_action,
    }


def status_exit_code(report):
    return STATUS_EXIT_CODES[report["state"]]


def print_runtime_status(report, json_output=False):
    if json_output:
        print(json.dumps(report, indent=2))
        return
    print(f"Instance: {report['instance']}")
    print(f"State: {report['state']}")
    print(f"Endpoint: {report['endpoint']}")
    reachable = report["endpoint_reachable"]
    print("Endpoint reachable: " + ("unknown" if reachable is None else str(reachable).lower()))
    for service in report["services"]:
        health = f", health={service['health']}" if service["health"] else ""
        print(f"Service {service['service']}: state={service['state']}{health}")
    for diagnostic in report["diagnostics"]:
        print(f"Diagnostic: {diagnostic}")
    print(f"Recommended action: {report['recommended_action']}")


def compile_resources(project: Path, compiled: Path):
    command = [
        sys.executable,
        str(RUNTIME / "scripts/compile_resources.py"),
        "--output",
        str(compiled),
    ]
    command.extend(["--project", str(project)])
    run(command)


def deploy_storage(project, state, overrides):
    compiled = state / "compiled"
    if (compiled / "dbt").is_dir():
        roots = resource_data_roots(project, state)
        roots.update(overrides or {})
        databases = storage_databases(compiled, roots, sqlite_only=True)
        registry_path = compiled / "dbt/events.json"
        registry = json.loads(registry_path.read_text()) if registry_path.is_file() else {}
        pending = dict(databases)
        deployed = set()
        while pending:
            for resource_id, database in list(pending.items()):
                names = registry.get(resource_id, {}).get("attachments", [])
                if not set(names) <= deployed:
                    continue
                attachments = {name: databases[name].path for name in names}
                deploy_resource(compiled / "dbt" / resource_id, database.path, attachments=attachments)
                deployed.add(resource_id)
                del pending[resource_id]
            if pending and all(not set(registry.get(name, {}).get("attachments", [])) <= deployed
                               for name in pending):
                raise ValueError(f"Cyclic SQLite attachment deployment: {', '.join(pending)}")
        return {
            name: {"attachments": [], "triggers": [], **registry.get(name, {}), "database": str(database.path)}
            for name, database in databases.items()
        }
    return {}


def stop_resource_events(state):
    configuration = state / "resource-events.json"
    if configuration.exists():
        configuration.unlink()
        with (state / "resource-events.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)


def start_resource_events(state, resources, compose, environment):
    if not any(resource.get("eventSource") for resource in resources.values()):
        return
    generation = secrets.token_hex(16)
    configuration = state / "resource-events.json"
    configuration.write_text(json.dumps({
        "generation": generation, "resources": resources,
        "extractor": [*compose, "exec", "-T", "form-api", "datapath-extract"],
    }))
    with (state / "resource-events.log").open("a") as log:
        subprocess.Popen(
            [sys.executable, str(RUNTIME / "scripts/resource_events.py"), str(state), generation],
            stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
            env=environment,
        )


def build_metadata(state):
    run(
        [
            sys.executable,
            str(RUNTIME / "scripts/build_metadata.py"),
            "--subgraphs",
            str(state / "compiled/hasura/subgraphs.json"),
            "--output",
            str(state / "engine/open_dd.json"),
        ]
    )


def graphql_request(port, query, variables=None):
    payload = {"query": query}
    if variables is not None:
        payload["variables"] = variables
    request = Request(
        f"http://127.0.0.1:{port}/graphql",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def smoke_test(env_file, compiled):
    port = environment_values(env_file).get("DATAPATH_GRAPHQL_PORT", "3281")
    last_result = None
    for _ in range(12):
        try:
            last_result = graphql_request(port, "query { __typename }")
            if not last_result.get("errors") and last_result.get("data", {}).get("__typename"):
                break
        except OSError as error:
            last_result = str(error)
        time.sleep(2)
    else:
        raise RuntimeError(f"GraphQL smoke test failed: {last_result}")

    frontend = compiled / "frontend"
    index = json.loads((frontend / "index.json").read_text())
    for resource_entry in index["resources"]:
        resource = json.loads((frontend / resource_entry["file"]).read_text())
        for query_id, query in resource.get("queries", {}).items():
            last_result = None
            for attempt in range(12):
                try:
                    if "smokeVariables" in query:
                        last_result = graphql_request(
                            port, query["document"], query["smokeVariables"]
                        )
                    else:
                        last_result = graphql_request(port, query["document"])
                except OSError as error:
                    last_result = str(error)
                else:
                    errors = last_result.get("errors")
                    if not errors:
                        break
                    transient = all(
                        isinstance(error, dict)
                        and error.get("message") == "internal error"
                        for error in errors
                    )
                    if not transient:
                        raise RuntimeError(
                            f"GraphQL query smoke test failed for "
                            f"{resource_entry['id']}:{query_id}: {errors}"
                        )
                if attempt < 11:
                    time.sleep(2)
            else:
                raise RuntimeError(
                    f"GraphQL query smoke test failed for "
                    f"{resource_entry['id']}:{query_id}: {last_result}"
                )


def start_runtime(project, state, instance, *, compile=True, prepare_images=None, storage_overrides=None):
    stop_resource_events(state)
    if compile:
        compile_resources(project, state / "compiled")
    # Retire an optional reader when the last DuckDB resource is removed.
    previous = state / "storage.compose.json"
    if not duckdb_services(state) and previous.is_file():
        storage = json.loads(previous.read_text())
        if storage.get("x-datapath-duckdb") or "duckdb-connector" in storage["services"]:
            _, environment, compose = runtime_context(state, instance)
            run(compose + ["--profile", "duckdb", "stop", "duckdb-connector"], environment=environment)
    configure_resource_storage(project, state, storage_overrides)
    resources = deploy_storage(project, state, storage_overrides)
    env_file, environment, compose = runtime_context(state, instance)
    if prepare_images == "build":
        run(compose + ["build", *LOCAL_IMAGE_SERVICES, *duckdb_services(state)], environment=environment)
    elif prepare_images == "pull":
        run(compose + ["pull", *LOCAL_IMAGE_SERVICES, *duckdb_services(state)], environment=environment)
    deploy_duckdb(project, state, storage_overrides, environment)
    build_metadata(state)
    print("Starting Hasura GraphQL Engine and gateway...")
    run(
        compose + [
            "up", "-d", "--force-recreate", "--remove-orphans", "--wait", "--wait-timeout", "90",
            *EXPECTED_RUNTIME_SERVICES, *duckdb_services(state),
        ],
        environment=environment,
    )
    smoke_test(env_file, state / "compiled")
    if not instance.endswith("-candidate"):
        start_resource_events(state, resources, compose, environment)
    port = environment_values(env_file).get("DATAPATH_GRAPHQL_PORT", "3281")
    print(f"Datapath data runtime is ready at http://127.0.0.1:{port}/graphql")


def stop_runtime(state, instance, action="stop"):
    stop_resource_events(state)
    _env_file, environment, compose = runtime_context(state, instance)
    if not duckdb_services(state):
        compose.extend(["--profile", "duckdb"])
    run(compose + [action], environment=environment)


def remove_tree(path):
    if path.exists():
        shutil.rmtree(path)


def backup_sqlite(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as origin:
        with closing(sqlite3.connect(destination)) as copy:
            origin.backup(copy)


class StorageDatabase(NamedTuple):
    relative: Path
    path: Path
    driver: str


def backup_database(source, destination, driver):
    if driver == "sqlite":
        return backup_sqlite(source, destination)
    if driver != "duckdb":
        raise ValueError(f"Unknown storage driver: {driver}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with (source.parent / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if Path(str(source) + ".wal").exists():
            raise ValueError("DuckDB must be checkpointed before backup")
        shutil.copy2(source, destination)


def storage_databases(compiled, roots, *, sqlite_only=False):
    databases = {}
    if not sqlite_only:
        for model in sorted((compiled / "duckdb").glob("*.json")):
            spec = json.loads(model.read_text())
            storage = spec["storage"]
            if not managed_duckdb(spec):
                continue
            name = storage["path"]
            directory = journal_directory(roots[model.stem], name)
            databases[model.stem] = StorageDatabase(Path("duckdb") / name, directory / name, "duckdb")
    for manifest in sorted((compiled / "dbt").glob("*/storage.json")):
        resource_id = manifest.parent.name
        root = roots[resource_id]
        path = Path(json.loads(manifest.read_text())["path"])
        database = (root / path).resolve()
        if path.is_absolute() or ".." in path.parts or root not in database.parents:
            raise ValueError(f"SQLite path escapes resource storage: {resource_id}/{path}")
        databases[resource_id] = StorageDatabase(path, database, "sqlite")
    return databases


def previous_storage_roots(state, current_roots):
    manifest = state / "storage.compose.json"
    if not manifest.is_file():
        return current_roots
    services = json.loads(manifest.read_text())["services"]
    readers = {mount["source"] for mount in services.get("duckdb-connector", {}).get("volumes", [])}
    roots = dict(current_roots)
    for mount in services.get("duckdb-connector", {}).get("volumes", []):
        if mount["target"].startswith("/databases/") and not mount.get("read_only"):
            roots[Path(mount["target"]).name] = Path(mount["source"]).resolve().parent
    for mount in services["form-api"]["volumes"]:
        if not mount["target"].startswith("/data/"):
            continue
        source = Path(mount["source"]).resolve()
        roots[Path(mount["target"]).name] = source.parent if mount["source"] in readers else source
    return roots


def restore_promotion_databases(database_backups):
    for database, (driver, snapshot) in database_backups.items():
        if driver == "duckdb":
            Path(str(database) + ".wal").unlink(missing_ok=True)
            if snapshot is None:
                database.unlink(missing_ok=True)
            else:
                database.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(snapshot, database)
        elif snapshot is not None:
            backup_sqlite(snapshot, database)
        else:
            for suffix in ("", "-journal", "-wal", "-shm"):
                database.with_name(database.name + suffix).unlink(missing_ok=True)


def promote_runtime(project, state, instance):
    candidate = state.parent / f".{state.name}-candidate"
    candidate_instance = f"{instance}-candidate"
    if (candidate / "runtime.env").exists():
        try:
            stop_runtime(candidate, candidate_instance, "down")
        except RuntimeError:
            pass
    remove_tree(candidate)
    active_cache = state / "compiled/.compile-cache.json"
    if active_cache.exists():
        candidate_cache = candidate / "compiled/.compile-cache.json"
        candidate_cache.parent.mkdir(parents=True)
        shutil.copy2(active_cache, candidate_cache)
    candidate_env, _candidate_environment, _candidate_compose = runtime_context(
        candidate, candidate_instance
    )
    set_environment_value(candidate_env, "DATAPATH_GRAPHQL_PORT", available_port())

    compile_resources(project, candidate / "compiled")
    active_roots = resource_data_roots(project, state)
    old_roots = previous_storage_roots(state, active_roots)
    old_databases = storage_databases(state / "compiled", old_roots)
    candidate_databases = storage_databases(candidate / "compiled", active_roots)
    candidate_storage = {}
    isolated_roots = {}
    for resource_id, (path, database, driver) in candidate_databases.items():
        root = isolated_roots.setdefault(active_roots[resource_id], candidate / "storage" / resource_id)
        candidate_storage[resource_id] = root
        if database.is_file() and not (root / path).exists():
            backup_database(database, root / path, driver)

    try:
        print("Starting isolated candidate runtime...")
        start_runtime(project, candidate, candidate_instance, compile=False, storage_overrides=candidate_storage)
        stop_runtime(candidate, candidate_instance, "down")
    except Exception:
        try:
            stop_runtime(candidate, candidate_instance, "down")
        except RuntimeError:
            pass
        raise

    backup = state / ".promotion-backup"
    remove_tree(backup)
    backup.mkdir(parents=True)
    promoted_names = ("compiled", "engine")
    print("Candidate passed health checks; promoting it to the active runtime...")
    stop_runtime(state, instance)
    swapped = []
    database_backups = {}
    active_start_attempted = False
    try:
        # For a path already in use, snapshot the active format.
        databases = {db.path: db.driver for entries in (candidate_databases, old_databases)
                     for db in entries.values()}
        for index, (database, driver) in enumerate(sorted(databases.items())):
            snapshot = None
            if database.is_file():
                snapshot = backup / "databases" / f"{index}.sqlite"
                backup_database(database, snapshot, driver)
            database_backups[database] = (driver, snapshot)
        for name in promoted_names:
            active_path = state / name
            if active_path.exists():
                active_path.replace(backup / name)
            swapped.append(name)
            (candidate / name).replace(active_path)
        active_start_attempted = True
        start_runtime(project, state, instance, compile=False, storage_overrides=active_roots)
    except Exception as promotion_error:
        print("Active runtime failed after promotion; restoring the previous snapshot...", file=sys.stderr)
        if active_start_attempted:
            stop_runtime(state, instance)
            restore_promotion_databases(database_backups)
        for name in swapped:
            remove_tree(state / name)
            previous = backup / name
            if previous.exists():
                previous.replace(state / name)
        start_runtime(project, state, instance, compile=False, storage_overrides=old_roots)
        remove_tree(backup)
        remove_tree(candidate)
        raise RuntimeError("Candidate promotion failed; previous runtime was restored") from promotion_error
    remove_tree(backup)
    remove_tree(candidate)
    print("Candidate runtime promoted successfully.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=["compile", "start", "promote", "stop", "status", "logs", "config-port"],
    )
    parser.add_argument("--project", type=Path)
    parser.add_argument("--state", type=Path, default=RUNTIME / ".runtime")
    parser.add_argument("--instance", default="local")
    image_mode = parser.add_mutually_exclusive_group()
    image_mode.add_argument("--build-images", action="store_true")
    image_mode.add_argument("--pull-images", action="store_true")
    parser.add_argument("--service", choices=[*EXPECTED_RUNTIME_SERVICES, "duckdb-connector", "rest-setup"])
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--tail", type=int, default=200)
    parser.add_argument("--port", type=int)
    parser.add_argument("--json", action="store_true", dest="json_output")
    args = parser.parse_args()
    project = (args.project or REPOSITORY / "examples/ui-vega/.datapath").resolve()
    state = args.state.resolve()

    if args.action == "status":
        env_file = state / "runtime.env"
        if env_file.exists():
            environment = os.environ.copy()
            environment["DATAPATH_STATE_DIR"] = str(state)
            compose = observe_compose(compose_command(env_file, args.instance), environment)
            port = environment_values(env_file).get("DATAPATH_GRAPHQL_PORT", "3281")
        else:
            compose = {
                "available": True,
                "services": [],
                "diagnostic": "Instance has no runtime environment",
            }
            port = "3281"
        endpoint = f"http://127.0.0.1:{port}"
        report = classify_runtime_status(args.instance, endpoint, compose, probe_gateway(endpoint), duckdb_services(state) + setup_services_for_status(state))
        print_runtime_status(report, args.json_output)
        raise SystemExit(status_exit_code(report))

    env_file, environment, compose = runtime_context(state, args.instance)

    if args.action == "config-port":
        if args.port is None:
            raise ValueError("config-port requires --port")
        configure_port(state, args.port)
        print(f"GraphQL and UI port for instance {args.instance} is now {args.port}.")
        return

    if args.action == "stop":
        stop_runtime(state, args.instance)
        print("Datapath data runtime stopped.")
        return
    if args.action == "logs":
        if args.tail < 0:
            raise ValueError("--tail must be zero or greater")
        command = compose + ["logs", "--tail", str(args.tail)]
        if args.follow:
            command.append("--follow")
        if args.service:
            command.append(args.service)
        run(command, environment=environment)
        return

    if args.action == "promote":
        promote_runtime(project, state, args.instance)
        return

    compile_resources(project, state / "compiled")
    if args.action == "compile":
        return
    start_runtime(
        project,
        state,
        args.instance,
        compile=False,
        prepare_images=(
            "build" if args.build_images
            else "pull" if args.pull_images
            else None
        ),
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
