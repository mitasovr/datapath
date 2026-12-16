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
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

if __package__:
    from .build_release_archive import snapshot_project
else:
    from build_release_archive import snapshot_project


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


def require_stopped(cli, instance, environment):
    result = run(cli + ["status", "--json", "--instance", instance],
                 environment=environment, check=False, capture=True)
    status = json.loads(result.stdout)
    if status["state"] != "stopped" or status["endpoint_reachable"]:
        raise RuntimeError(f"Expected a new stopped instance: {status}")


def runtime_config(port, path):
    with urlopen(f"http://127.0.0.1:{port}/runtime/{path}", timeout=15) as response:
        return json.load(response)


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


def query_rows(port, field, columns, sort_key):
    request = Request(
        f"http://127.0.0.1:{port}/graphql",
        data=json.dumps({"query": f"query {{ {field} {{ {columns} }} }}"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=15) as response:
        payload = json.load(response)
    if payload.get("errors"):
        raise RuntimeError(f"GraphQL query failed: {payload['errors']}")
    return sorted(payload["data"][field], key=sort_key)


INVENTORY_EXPECTED = [
    {"sku": "DP-DEMO-A", "label": "Desk lamp", "quantity": 7},
    {"sku": "DP-DEMO-B", "label": "Notebook", "quantity": 0},
]


def require_inventory(port, expected):
    actual = query_rows(port, "inventory__stock__inventory_items", "sku label quantity",
                        lambda row: row["sku"])
    if actual != expected:
        raise RuntimeError(f"Unexpected published inventory: {actual}; expected {expected}")


def upload_csv(port, csv, filename="fixture.csv"):
    boundary = "datapath-file-acceptance"
    header = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="type"\r\n\r\ninventory_import\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="items"; filename="{filename}"\r\n'
        'Content-Type: text/csv\r\n\r\n'
    )
    request = Request(
        f"http://127.0.0.1:{port}/api/forms",
        data=header.encode() + csv + f"\r\n--{boundary}--\r\n".encode(),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urlopen(request, timeout=60) as response:
        return json.load(response)


def inventory_smoke_test(port, project):
    require_inventory(port, [])
    fixture = (project / "fixtures/inventory.csv").read_bytes()
    for _ in range(2):
        upload_csv(port, fixture)
        require_inventory(port, INVENTORY_EXPECTED)
    try:
        upload_csv(port, b"SKU,Item,On hand\nDP-REJECT,Invalid quantity,-1\nDP-PARTIAL,Valid sibling,4\n",
                   filename="invalid-inventory.csv")
    except HTTPError as error:
        error.close()
    else:
        raise RuntimeError("An invalid inventory batch was accepted")
    require_inventory(port, INVENTORY_EXPECTED)
    try:
        upload_csv(port, b"x" * (20 * 1024 * 1024 + 1))
    except HTTPError as error:
        with error:
            if error.code != 413 or json.load(error).get("code") != "body_too_large":
                raise RuntimeError(f"Unexpected upload rejection: HTTP {error.code}") from error
    else:
        raise RuntimeError("An oversized file was accepted")
    require_inventory(port, INVENTORY_EXPECTED)


def wait_for_watcher(state: Path, previous_success, previous_attempt=None):
    status = state / "diagnostics/source-watcher.json"
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        if status.exists():
            value = json.loads(status.read_text())
            if previous_attempt is None or value.get("lastAttemptAt") != previous_attempt:
                if value.get("status") in ("failed", "invalid"):
                    raise RuntimeError(f"Watcher update failed: {value}")
                if value.get("status") == "ready" and value.get("lastSuccessAt") != previous_success:
                    return value
        time.sleep(1)
    raise RuntimeError("Timed out waiting for watcher promotion")


def stage_project(workspace: Path) -> Path:
    source = REPOSITORY / "examples/ui-vega"
    project = workspace / "examples/ui-vega"
    manifest = source / ".datapath/project.json"
    content, snapshots = snapshot_project(manifest)
    shutil.copytree(source, project, ignore=shutil.ignore_patterns(".datapath-data"))
    (project / manifest.relative_to(source)).write_bytes(content)
    for destination, path in snapshots.items():
        target = project / destination.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    return project


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", action="store_true", help="Keep containers and state for debugging")
    args = parser.parse_args()
    temporary = Path(tempfile.mkdtemp(prefix="datapath-acceptance-"))
    project = stage_project(temporary)
    data_home = temporary / "data"
    instance = "acceptance-" + uuid4().hex[:12]
    state = data_home / "instances" / instance
    port = free_port()
    environment = os.environ.copy()
    environment["DATAPATH_DATA_HOME"] = str(data_home)
    environment["DATAPATH_VERSION"] = "dev"
    namespace = f"datapath-{instance}"
    environment["DATAPATH_IMAGE_NAMESPACE"] = namespace

    cli = [sys.executable, str(CLI)]
    state.mkdir(parents=True)
    try:
        run(cli + ["config", "set", "port", str(port), "--instance", instance], environment=environment)
        require_stopped(cli, instance, environment)
        run(cli + ["start", "--project", str(project), "--instance", instance, "--build-images"], environment=environment)
        graphql_smoke_test(port)
        inventory_smoke_test(port, project)
        print("PASS inventory")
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
        old_pointer = runtime_config(port, "revision.json")
        interface = json.loads(watched_file.read_text())
        title = "Delivery acceptance dashboard"
        props = interface["elements"][interface["root"]]["props"]
        sheet = watched_file.parent / props["styles"]["$file"]
        sheet.write_text(sheet.read_text() + f"\n/* {title} */\n")
        watcher = wait_for_watcher(state, previous_success)
        if watcher.get("mode") != "frontend-only":
            raise RuntimeError("An interface-only change rebuilt the backend")
        new_pointer = runtime_config(port, "revision.json")
        if new_pointer["revision"] == old_pointer["revision"]:
            raise RuntimeError("The gateway still serves the old UI revision")
        for pointer, should_contain_title in ((old_pointer, False), (new_pointer, True)):
            index = runtime_config(port, pointer["index"])
            dashboard = next(entry for entry in index["resources"] if entry["id"] == "dashboard")
            if (title in json.dumps(runtime_config(port, dashboard["file"]))) != should_contain_title:
                raise RuntimeError("The runtime pointer did not resolve to the expected immutable UI")
        graphql_smoke_test(port)

        print("PASS ui-revision")
        run(cli + ["restart", "--instance", instance], environment=environment)
        graphql_smoke_test(port)
        require_inventory(port, INVENTORY_EXPECTED)
        print("PASS restart-persistence")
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
            for image in ("steampipe", "frontend", "form-api", "sqlite-connector"):
                run(
                    ["docker", "image", "rm", f"{namespace}/datapath-{image}:dev"],
                    environment=environment,
                    check=False,
                    capture=True,
                )
            shutil.rmtree(temporary, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
