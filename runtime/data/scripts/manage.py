#!/usr/bin/env python3
"""Compile resources and manage the shared local data runtime."""

import argparse
import os
import json
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


RUNTIME = Path(__file__).resolve().parents[1]
REPOSITORY = RUNTIME.parents[1]
LOCAL_IMAGE_SERVICES = ["steampipe", "form-api", "sqlite-connector", "gateway"]
EXPECTED_RUNTIME_SERVICES = [
    "steampipe",
    "connector",
    "engine",
    "form-api",
    "sqlite-connector",
    "gateway",
]
STATUS_EXIT_CODES = {"running": 0, "degraded": 1, "unknown": 2, "stopped": 3}


def run(command, *, capture=False, environment=None):
    result = subprocess.run(
        command, cwd=RUNTIME, text=True, capture_output=capture, env=environment
    )
    if result.returncode:
        if capture and result.stderr:
            print(result.stderr, file=sys.stderr)
        raise RuntimeError(f"Command failed: {command[0]} exited with {result.returncode}")
    return result.stdout if capture else None


def ensure_environment(state, env_file):
    state.mkdir(parents=True, exist_ok=True)
    if env_file.exists():
        return
    env_file.write_text(
        "STEAMPIPE_DATABASE_PASSWORD=" + secrets.token_hex(24) + "\n"
        "NDC_DATABASE_PASSWORD=" + secrets.token_hex(24) + "\n"
        "DATAPATH_GRAPHQL_PORT=" + os.environ.get("DATAPATH_GRAPHQL_PORT", "3281") + "\n"
        "STEAMPIPE_LOG_LEVEL=error\n"
        "STEAMPIPE_CACHE_MAX_TTL=300\n"
    )
    env_file.chmod(0o600)


def compose_command(env_file, instance):
    return [
        "docker", "compose", "--project-name", f"datapath-{instance}",
        "--env-file", str(env_file), "-f", str(RUNTIME / "compose.yaml")
    ]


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


def configure_port(state, port):
    if not 1 <= port <= 65535:
        raise ValueError("Port must be between 1 and 65535")
    env_file = state / "runtime.env"
    ensure_environment(state, env_file)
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


def classify_runtime_status(instance, endpoint, compose, gateway):
    services = compose["services"]
    observed = {service["service"]: service for service in services}
    missing = [service for service in EXPECTED_RUNTIME_SERVICES if service not in observed]
    unhealthy = [
        service["service"]
        for service in services
        if service["service"] in EXPECTED_RUNTIME_SERVICES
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


def compile_resources(projects: list[Path], compiled: Path):
    command = [
        sys.executable,
        str(RUNTIME / "scripts/compile_resources.py"),
        "--output",
        str(compiled),
    ]
    for project in projects:
        command.extend(["--project", str(project)])
    run(command)


def build_metadata(compose, state, environment):
    connector_directory = state / "connector"
    connector_directory.mkdir(parents=True, exist_ok=True)
    if not (connector_directory / "configuration.json").exists():
        run(compose + ["run", "--rm", "configure", "--context", "/etc/connector", "initialize"], environment=environment)
    run(compose + ["run", "--rm", "configure", "--context", "/etc/connector", "update"], environment=environment)
    snapshot = run(
        compose
        + [
            "run",
            "--rm",
            "--no-deps",
            "--entrypoint",
            "ndc-postgres",
            "configure",
            "print-schema-and-capabilities",
            "--configuration",
            "/etc/connector",
        ],
        capture=True, environment=environment,
    )
    json.loads(snapshot)
    ndc_schema = connector_directory / "ndc-schema.json"
    ndc_schema.write_text(snapshot)
    run(
        [
            sys.executable,
            str(RUNTIME / "scripts/build_metadata.py"),
            "--subgraphs",
            str(state / "compiled/hasura/subgraphs.json"),
            "--ndc-schema",
            str(ndc_schema),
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


def start_runtime(projects, state, instance, *, compile=True, prepare_images=None):
    env_file, environment, compose = runtime_context(state, instance)
    if compile:
        compile_resources(projects, state / "compiled")
    print("Building and starting the shared Steampipe service...")
    if prepare_images == "build":
        run(compose + ["build", *LOCAL_IMAGE_SERVICES], environment=environment)
    elif prepare_images == "pull" and os.environ.get("DATAPATH_IMAGE_PULL") != "never":
        run(compose + ["pull", *LOCAL_IMAGE_SERVICES], environment=environment)
    run(
        compose + [
            "up", "-d", "--force-recreate", "--remove-orphans", "--wait",
            "--wait-timeout", "180", "steampipe",
        ],
        environment=environment,
    )
    print("Introspecting the compiled SQL surface through the Hasura PostgreSQL connector...")
    build_metadata(compose, state, environment)
    print("Starting Hasura GraphQL Engine and gateway...")
    run(
        compose + [
            "up", "-d", "--force-recreate", "--wait", "--wait-timeout", "90",
            "connector", "engine", "form-api", "sqlite-connector", "gateway",
        ],
        environment=environment,
    )
    smoke_test(env_file, state / "compiled")
    port = environment_values(env_file).get("DATAPATH_GRAPHQL_PORT", "3281")
    print(f"Datapath data runtime is ready at http://127.0.0.1:{port}/graphql")


def stop_runtime(state, instance, action="stop"):
    _env_file, environment, compose = runtime_context(state, instance)
    run(compose + [action], environment=environment)


def remove_tree(path):
    if path.exists():
        shutil.rmtree(path)


def promote_runtime(projects, state, instance):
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

    try:
        print("Starting isolated candidate runtime...")
        start_runtime(projects, candidate, candidate_instance)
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
    promoted_names = ("compiled", "connector", "engine")
    print("Candidate passed health checks; promoting it to the active runtime...")
    stop_runtime(state, instance)
    swapped = []
    try:
        for name in promoted_names:
            active_path = state / name
            if active_path.exists():
                active_path.replace(backup / name)
            swapped.append(name)
            (candidate / name).replace(active_path)
        start_runtime(projects, state, instance, compile=False)
    except Exception as promotion_error:
        print("Active runtime failed after promotion; restoring the previous snapshot...", file=sys.stderr)
        try:
            stop_runtime(state, instance)
        except RuntimeError:
            pass
        for name in swapped:
            remove_tree(state / name)
            previous = backup / name
            if previous.exists():
                previous.replace(state / name)
        start_runtime(projects, state, instance, compile=False)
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
    parser.add_argument("--project", type=Path, action="append")
    parser.add_argument("--state", type=Path, default=RUNTIME / ".runtime")
    parser.add_argument("--instance", default="local")
    parser.add_argument("--build-images", action="store_true")
    parser.add_argument("--service", choices=["steampipe", "connector", "engine", "form-api", "sqlite-connector", "gateway"])
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--tail", type=int, default=200)
    parser.add_argument("--port", type=int)
    parser.add_argument("--json", action="store_true", dest="json_output")
    args = parser.parse_args()
    projects = [project.resolve() for project in (args.project or [REPOSITORY / "examples/ui-vega/.datapath"])]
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
        report = classify_runtime_status(args.instance, endpoint, compose, probe_gateway(endpoint))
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
        run(compose + ["stop"], environment=environment)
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
        promote_runtime(projects, state, args.instance)
        return

    compile_resources(projects, state / "compiled")
    if args.action == "compile":
        return
    start_runtime(
        projects,
        state,
        args.instance,
        compile=False,
        prepare_images="build" if args.build_images else "pull",
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
