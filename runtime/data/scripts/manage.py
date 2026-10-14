#!/usr/bin/env python3
"""Compile resources and manage the shared local data runtime."""

import argparse
import json
import secrets
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen


RUNTIME = Path(__file__).resolve().parents[1]
REPOSITORY = RUNTIME.parents[1]
STATE = RUNTIME / ".runtime"
COMPILED = STATE / "compiled"
ENV_FILE = STATE / "runtime.env"


def run(command, *, capture=False):
    result = subprocess.run(command, cwd=RUNTIME, text=True, capture_output=capture)
    if result.returncode:
        if capture and result.stderr:
            print(result.stderr, file=sys.stderr)
        raise RuntimeError(f"Command failed: {command[0]} exited with {result.returncode}")
    return result.stdout if capture else None


def ensure_environment():
    STATE.mkdir(parents=True, exist_ok=True)
    if ENV_FILE.exists():
        return
    ENV_FILE.write_text(
        "STEAMPIPE_DATABASE_PASSWORD=" + secrets.token_hex(24) + "\n"
        "NDC_DATABASE_PASSWORD=" + secrets.token_hex(24) + "\n"
        "DATAPATH_GRAPHQL_PORT=3281\n"
        "STEAMPIPE_LOG_LEVEL=error\n"
        "STEAMPIPE_CACHE_MAX_TTL=300\n"
    )
    ENV_FILE.chmod(0o600)


def compose_command():
    return ["docker", "compose", "--env-file", str(ENV_FILE), "-f", str(RUNTIME / "compose.yaml")]


def environment_values():
    values = {}
    for line in ENV_FILE.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def compile_resources(project: Path):
    run(
        [
            sys.executable,
            str(RUNTIME / "scripts/compile_resources.py"),
            "--project",
            str(project),
            "--output",
            str(COMPILED),
        ]
    )


def build_metadata(compose):
    connector_directory = STATE / "connector"
    connector_directory.mkdir(parents=True, exist_ok=True)
    if not (connector_directory / "configuration.json").exists():
        run(compose + ["run", "--rm", "configure", "--context", "/etc/connector", "initialize"])
    run(compose + ["run", "--rm", "configure", "--context", "/etc/connector", "update"])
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
        capture=True,
    )
    json.loads(snapshot)
    ndc_schema = connector_directory / "ndc-schema.json"
    ndc_schema.write_text(snapshot)
    run(
        [
            sys.executable,
            str(RUNTIME / "scripts/build_metadata.py"),
            "--subgraphs",
            str(COMPILED / "hasura/subgraphs.json"),
            "--ndc-schema",
            str(ndc_schema),
            "--output",
            str(STATE / "engine/open_dd.json"),
        ]
    )


def smoke_test():
    port = environment_values().get("DATAPATH_GRAPHQL_PORT", "3281")
    last_result = None
    for _ in range(12):
        request = Request(
            f"http://127.0.0.1:{port}/graphql",
            data=json.dumps(
                {
                    "query": "query { dashboard__hackernews__hackernews_top(order_by: [{score: desc}], limit: 1) { id title score } }"
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=10) as response:
                last_result = json.load(response)
            if not last_result.get("errors") and last_result.get("data", {}).get(
                "dashboard__hackernews__hackernews_top"
            ):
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
    args = parser.parse_args()
    project = args.project.resolve()

    ensure_environment()
    compose = compose_command()

    if args.action == "stop":
        run(compose + ["stop"])
        print("Datapath data runtime stopped.")
        return
    if args.action == "status":
        run(compose + ["ps"])
        return

    compile_resources(project)
    if args.action == "compile":
        return

    print("Building and starting the shared Steampipe service...")
    run(compose + ["build", "steampipe"])
    run(compose + ["up", "-d", "--force-recreate", "--remove-orphans", "--wait", "--wait-timeout", "180", "steampipe"])
    print("Introspecting the compiled SQL surface through the Hasura PostgreSQL connector...")
    build_metadata(compose)
    print("Starting Hasura GraphQL Engine and gateway...")
    run(compose + ["up", "-d", "--force-recreate", "--wait", "--wait-timeout", "90", "connector", "engine", "gateway"])
    smoke_test()
    port = environment_values().get("DATAPATH_GRAPHQL_PORT", "3281")
    print(f"Datapath data runtime is ready at http://127.0.0.1:{port}/graphql")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
