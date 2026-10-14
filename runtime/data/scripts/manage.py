#!/usr/bin/env python3
"""Compile resources and manage the shared local data runtime."""

import argparse
import os
import json
import secrets
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen


RUNTIME = Path(__file__).resolve().parents[1]
REPOSITORY = RUNTIME.parents[1]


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
        "DATAPATH_GRAPHQL_PORT=3281\n"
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


def compile_resources(project: Path, compiled: Path):
    run(
        [
            sys.executable,
            str(RUNTIME / "scripts/compile_resources.py"),
            "--project",
            str(project),
            "--output",
            str(compiled),
        ]
    )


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


def smoke_test(env_file):
    port = environment_values(env_file).get("DATAPATH_GRAPHQL_PORT", "3281")
    last_result = None
    for _ in range(12):
        request = Request(
            f"http://127.0.0.1:{port}/graphql",
            data=json.dumps(
                {
                    "query": "query { __typename }"
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=10) as response:
                last_result = json.load(response)
            if not last_result.get("errors") and last_result.get("data", {}).get("__typename"):
                return
        except OSError as error:
            last_result = str(error)
        time.sleep(2)
    raise RuntimeError(f"GraphQL smoke test failed: {last_result}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["compile", "start", "stop", "status"])
    parser.add_argument(
        "--project",
        type=Path,
        default=REPOSITORY / "examples/ui-vega/.datapath",
    )
    parser.add_argument("--state", type=Path, default=RUNTIME / ".runtime")
    parser.add_argument("--instance", default="local")
    parser.add_argument("--build-images", action="store_true")
    args = parser.parse_args()
    project = args.project.resolve()
    state = args.state.resolve()
    compiled = state / "compiled"
    env_file = state / "runtime.env"

    ensure_environment(state, env_file)
    environment = os.environ.copy()
    environment["DATAPATH_STATE_DIR"] = str(state)
    compose = compose_command(env_file, args.instance)

    if args.action == "stop":
        run(compose + ["stop"], environment=environment)
        print("Datapath data runtime stopped.")
        return
    if args.action == "status":
        run(compose + ["ps"], environment=environment)
        return

    compile_resources(project, compiled)
    if args.action == "compile":
        return

    print("Building and starting the shared Steampipe service...")
    if args.build_images:
        run(compose + ["build", "steampipe", "gateway"], environment=environment)
    else:
        run(compose + ["pull", "steampipe", "gateway"], environment=environment)
    run(compose + ["up", "-d", "--force-recreate", "--remove-orphans", "--wait", "--wait-timeout", "180", "steampipe"], environment=environment)
    print("Introspecting the compiled SQL surface through the Hasura PostgreSQL connector...")
    build_metadata(compose, state, environment)
    print("Starting Hasura GraphQL Engine and gateway...")
    run(compose + ["up", "-d", "--force-recreate", "--wait", "--wait-timeout", "90", "connector", "engine", "gateway"], environment=environment)
    smoke_test(env_file)
    port = environment_values(env_file).get("DATAPATH_GRAPHQL_PORT", "3281")
    print(f"Datapath data runtime is ready at http://127.0.0.1:{port}/graphql")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
