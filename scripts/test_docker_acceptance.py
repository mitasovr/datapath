#!/usr/bin/env python3
"""Run a clean named-instance acceptance test against locally built images."""

from __future__ import annotations

import argparse
from datetime import datetime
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


def upload_csv(port, csv, type_name="inventory_import", field="items", filename="fixture.csv", **fields):
    boundary = "datapath-file-acceptance"
    header = "".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
        for name, value in {"type": type_name, **fields}.items()
    )
    header += (
        f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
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
    with urlopen(f"http://127.0.0.1:{port}/api/processing/uploads?resourceId=inventory",
                 timeout=15) as response:
        jobs = json.load(response)["items"]
    failed = [job["stage"] for job in jobs if job["name"] == "invalid-inventory.csv"]
    if failed != ["failed"]:
        raise RuntimeError(f"Unexpected processing state for rejected inventory: {failed}")
    require_inventory(port, INVENTORY_EXPECTED)
    try:
        upload_csv(port, b"x" * (20 * 1024 * 1024 + 1))
    except HTTPError as error:
        with error:
            if error.code != 400 or json.load(error).get("code") != "body_too_large":
                raise RuntimeError(f"Unexpected upload rejection: HTTP {error.code}") from error
    else:
        raise RuntimeError("An oversized file was accepted")
    require_inventory(port, INVENTORY_EXPECTED)


def banking_rows(port):
    return query_rows(port, "banking__sources__transactions",
                      "occurred_at value currency description provider_id subject_id",
                      lambda row: (row["subject_id"], row["occurred_at"]))


def banking_smoke_test(port):
    if banking_rows(port):
        raise RuntimeError("Expected an empty banking resource")
    csv = (
        b"Transactions,column_2,column_3,column_4,column_5,column_6,column_7,column_8\n"
        b"15.07.2026 12:34,POS Payment,Sample shop,reference-1,4.5,EUR,,\n"
        b"16.07.2026 12:34,Bank Transfer,Sample credit,reference-2,,,25,EUR\n"
    )
    expected = []
    for subject in ("acceptance-a", "acceptance-b"):
        request = Request(
            f"http://127.0.0.1:{port}/api/forms",
            data=json.dumps({
                "type": "bank_source_instance", "name": subject, "subject_id": subject,
                "provider_id": "icard", "statement_timezone": "Europe/Sofia",
            }).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request, timeout=15) as response:
            source_id = json.load(response)["uuid"]
        expected.extend([
            (subject, "icard", "2026-07-15T09:34:00+00:00", -4.5, "EUR", "Sample shop"),
            (subject, "icard", "2026-07-16T09:34:00+00:00", 25, "EUR", "Sample credit"),
        ])
        for _ in range(2):
            upload_csv(port, csv, "bank_statement_import", "tables", source_instance_id=source_id)
            actual = [
                (row["subject_id"], row["provider_id"],
                 datetime.fromisoformat(row["occurred_at"]), row["value"],
                 row["currency"], row["description"])
                for row in banking_rows(port)
            ]
            wanted = [(s, p, datetime.fromisoformat(t), v, c, d) for s, p, t, v, c, d in expected]
            if actual != wanted:
                raise RuntimeError(f"Unexpected published bank transactions: {actual}; expected {wanted}")
    return banking_rows(port)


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", action="store_true", help="Keep containers and state for debugging")
    parser.add_argument("--browser", action="store_true", help="Run PDF, XLS and onboarding in Chromium")
    args = parser.parse_args()
    if args.browser:
        from banking_browser_acceptance import hide_xls_format, run_browser_scenarios
    temporary = Path(tempfile.mkdtemp(prefix="datapath-acceptance-"))
    project = temporary / "examples/ui-vega"
    shutil.copytree(REPOSITORY / "examples/ui-vega", project,
                    ignore=shutil.ignore_patterns(".datapath-data"))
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
        restore = hide_xls_format(project) if args.browser else None
        run(cli + ["config", "set", "port", str(port), "--instance", instance], environment=environment)
        require_stopped(cli, instance, environment)
        run(cli + ["start", "--project", str(project), "--instance", instance, "--build-images"], environment=environment)
        graphql_smoke_test(port)
        if args.browser:
            run_browser_scenarios(port, state, temporary, restore)
            return 0
        inventory_smoke_test(port, project)
        print("PASS inventory")
        banking = banking_smoke_test(port)
        print("PASS banking")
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
        interface["elements"]["navigation"]["props"]["title"] = title
        watched_file.write_text(json.dumps(interface))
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
        if banking_rows(port) != banking:
            raise RuntimeError("Published bank transactions changed after restart")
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
