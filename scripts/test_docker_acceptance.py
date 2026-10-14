#!/usr/bin/env python3
"""Run a clean named-instance acceptance test against locally built images."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen


REPOSITORY = Path(__file__).resolve().parents[1]
CLI = REPOSITORY / "runtime/cli/datapath.py"
COMPOSE = REPOSITORY / "runtime/data/compose.yaml"


def run(command, *, environment, check=True, capture=False):
    return subprocess.run(
        command,
        cwd=REPOSITORY,
        env=environment,
        text=True,
        check=check,
        capture_output=capture,
    )


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def graphql_smoke_test(port):
    request = Request(
        f"http://127.0.0.1:{port}/graphql",
        data=json.dumps({"query": "query { __typename }"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=15) as response:
        payload = json.load(response)
    if payload != {"data": {"__typename": "Query"}}:
        raise RuntimeError(f"Unexpected GraphQL response: {payload}")


def wait_for_watcher(state: Path, previous_success):
    status = state / "diagnostics/source-watcher.json"
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        if status.exists():
            value = json.loads(status.read_text())
            if value.get("status") == "failed" or value.get("status") == "invalid":
                raise RuntimeError(f"Watcher update failed: {value}")
            if value.get("status") == "ready" and value.get("lastSuccessAt") != previous_success:
                return value
        time.sleep(1)
    raise RuntimeError("Timed out waiting for watcher promotion")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", action="store_true", help="Keep containers and state for debugging")
    args = parser.parse_args()
    temporary = Path(tempfile.mkdtemp(prefix="datapath-acceptance-"))
    project = temporary / "project"
    shutil.copytree(REPOSITORY / "examples/ui-vega", project)
    data_home = temporary / "data"
    instance = "acceptance"
    state = data_home / "instances" / instance
    port = free_port()
    environment = os.environ.copy()
    environment["DATAPATH_DATA_HOME"] = str(data_home)
    environment["DATAPATH_VERSION"] = "dev"

    cli = [sys.executable, str(CLI)]
    try:
        run(cli + ["config", "set", "port", str(port), "--instance", instance], environment=environment)
        run(cli + ["source", "add", str(project), "--watch", "--instance", instance], environment=environment)
        run(cli + ["start", "--instance", instance], environment=environment)
        graphql_smoke_test(port)
        run(cli + ["status", "--instance", instance], environment=environment)
        run(cli + ["logs", "gateway", "--tail", "20", "--instance", instance], environment=environment)

        resource_directory = project / ".datapath/resources/dashboard"
        resource_index = json.loads((resource_directory / "index.json").read_text())
        watched_file = resource_directory / resource_index["interfaces"][0]["file"]
        previous_success = None
        status = state / "diagnostics/source-watcher.json"
        if status.exists():
            previous_success = json.loads(status.read_text()).get("lastSuccessAt")
            status.unlink()
        watched_file.write_text(watched_file.read_text() + "\n")
        wait_for_watcher(state, previous_success)
        graphql_smoke_test(port)

        run(cli + ["restart", "--instance", instance], environment=environment)
        graphql_smoke_test(port)
        print(f"Acceptance test passed for instance {instance} on port {port}.")
        return 0
    finally:
        if args.keep:
            print(f"Keeping acceptance environment at {temporary}")
        else:
            run(cli + ["stop", "--instance", instance], environment=environment, check=False)
            env_file = state / "runtime.env"
            if env_file.exists():
                cleanup_environment = environment.copy()
                cleanup_environment["DATAPATH_STATE_DIR"] = str(state)
                run(
                    [
                        "docker", "compose", "--project-name", f"datapath-{instance}",
                        "--env-file", str(env_file), "-f", str(COMPOSE), "down", "-v",
                    ],
                    environment=cleanup_environment,
                    check=False,
                )
            run(
                ["docker", "volume", "rm", f"datapath-{instance}-candidate_steampipe_plugins"],
                environment=environment,
                check=False,
                capture=True,
            )
            shutil.rmtree(temporary, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
