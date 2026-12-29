#!/usr/bin/env python3
"""Run a clean named-instance acceptance test against locally built images."""

from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.parse import urljoin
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


class ModuleScripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sources = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "script" and attributes.get("type") == "module" and attributes.get("src"):
            self.sources.append(attributes["src"])


def navigation_smoke_test(port):
    """Check the deployed shell and its actual modules, including a stale asset URL."""
    base = f"http://127.0.0.1:{port}"
    issues = []
    entrypoints = None
    for route in ("/", "/files", "/files/selected/details"):
        with urlopen(base + route, timeout=15) as page:
            if page.geturl() != base + route or page.headers.get_content_type() != "text/html":
                raise RuntimeError(f"Expected application HTML at {route}")
            if "no-store" not in page.headers.get("Cache-Control", ""):
                issues.append(f"{route} can cache stale module URLs")
            scripts = ModuleScripts()
            scripts.feed(page.read().decode())
        if not scripts.sources or (entrypoints and scripts.sources != entrypoints):
            raise RuntimeError(f"Missing or inconsistent application modules at {route}")
        entrypoints = scripts.sources
        for src in entrypoints:
            src = urljoin("/", src)
            if not src.startswith("/assets/") or not src.endswith(".js"):
                raise RuntimeError(f"Unexpected application module URL at {route}")
            with urlopen(base + src, timeout=15) as script:
                if script.headers.get_content_type() not in ("application/javascript", "text/javascript"):
                    issues.append(f"{route} module {src} returned {script.headers.get_content_type()}")
                body = script.read().lstrip()
                if not body or body.startswith(b"<"):
                    issues.append(f"{route} module {src} is empty or markup")
    for path in ("/assets/index-obsolete.js", "/assets/index-obsolete.css", "/runtime/missing.json"):
        try:
            with urlopen(base + path, timeout=15) as response:
                issues.append(f"{path} returned {response.status} {response.headers.get_content_type()} instead of 404")
        except HTTPError as error:
            if error.code != 404:
                raise
            error.close()
    with urlopen(base + "/assets/resource-worker-entry.js", timeout=15) as worker:
        if "connect-src 'none'" not in worker.headers.get("Content-Security-Policy", ""):
            issues.append("ResourceWorker lost its network restriction")
    if issues:
        raise RuntimeError(" | ".join(issues))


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


def require_upload_count(port, expected):
    query = """
    query {
      uploader__files__browse_table(
        where: {kind: {_eq: "table"}, table_name: {_eq: "uploaded_files"}}
      ) { row_count }
    }
    """
    request = Request(
        f"http://127.0.0.1:{port}/graphql",
        data=json.dumps({"query": query}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=15) as response:
        payload = json.load(response)
    if payload != {"data": {"uploader__files__browse_table": [{"row_count": expected}]}}:
        raise RuntimeError(f"Expected {expected} uploaded files, got {payload}")


def upload_csv(port, csv, filename="fixture.csv"):
    boundary = "datapath-file-acceptance"
    header = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="type"\r\n\r\nuploader_file\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        'Content-Type: text/csv\r\n\r\n'
    )
    request = Request(
        f"http://127.0.0.1:{port}/api/forms",
        data=header.encode() + csv + f"\r\n--{boundary}--\r\n".encode(),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urlopen(request, timeout=60) as response:
        return json.load(response)


def upload_smoke_test(port):
    require_upload_count(port, 0)
    fixture = b"Name,Value\nExample,42\n"
    upload_csv(port, fixture)
    require_upload_count(port, 1)
    try:
        upload_csv(port, fixture)
    except HTTPError as error:
        with error:
            if error.code != 422:
                raise
    else:
        raise RuntimeError("A duplicate file was accepted")
    require_upload_count(port, 1)
    try:
        upload_csv(port, b"x" * (20 * 1024 * 1024 + 1))
    except HTTPError as error:
        with error:
            if error.code != 413 or json.load(error).get("code") != "body_too_large":
                raise RuntimeError(f"Unexpected upload rejection: HTTP {error.code}") from error
    else:
        raise RuntimeError("An oversized file was accepted")
    require_upload_count(port, 1)


def stage_project(workspace: Path) -> Path:
    source = REPOSITORY / "examples/basic"
    project = workspace / "examples/basic"
    manifest = source / ".datapath/project.json"
    content = snapshot_project(manifest)
    shutil.copytree(source, project, ignore=shutil.ignore_patterns(".datapath-data"))
    (project / manifest.relative_to(source)).write_bytes(content)
    return project


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", action="store_true", help="Keep containers and state for debugging")
    args = parser.parse_args()
    temporary = Path(tempfile.mkdtemp(prefix="datapath-acceptance-"))
    project = stage_project(temporary)
    data_home = temporary / "data"
    instance = "acceptance-" + uuid4().hex[:12]
    state = data_home / ".runtime" / instance
    port = free_port()
    environment = os.environ.copy()
    environment["DATAPATH_VERSION"] = "dev"
    namespace = f"datapath-{instance}"
    environment["DATAPATH_IMAGE_NAMESPACE"] = namespace

    cli = [sys.executable, str(CLI)]
    store = temporary / "store"
    store.mkdir()
    resource_directory = project / ".datapath/resources/uploader"
    launch = ["--resource", str(resource_directory), "--instance", instance, "--work-dir", str(data_home),
              "--resource-store", str(store), "--port", str(port), "--base-path", "/"]
    try:
        run(cli + ["start", *launch, "--build-images"], environment=environment)
        graphql_smoke_test(port)
        navigation_smoke_test(port)
        upload_smoke_test(port)
        print("PASS upload")
        run(cli + ["status", "--instance", instance], environment=environment)
        run(cli + ["logs", "gateway", "--tail", "20", "--instance", instance], environment=environment)

        resource_index = json.loads((resource_directory / "index.json").read_text())
        old_pointer = runtime_config(port, "revision.json")
        title = "Delivery acceptance upload"
        sheet = resource_directory / resource_index["ui"]["styles"]
        sheet.write_text(sheet.read_text() + f"\n/* {title} */\n")
        run(cli + ["restart", *launch], environment=environment)
        new_pointer = runtime_config(port, "revision.json")
        if new_pointer["revision"] == old_pointer["revision"]:
            raise RuntimeError("The gateway still serves the old UI revision")
        index = runtime_config(port, new_pointer["index"])
        root, = index["resources"]
        if root["id"] != "uploader" or root["prefix"] or title not in json.dumps(runtime_config(port, root["file"])):
            raise RuntimeError("Unexpected root UI after restart")
        print("PASS ui-revision")
        graphql_smoke_test(port)
        require_upload_count(port, 1)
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
                        "--env-file", str(env_file), "-f", str(COMPOSE), "--profile", "duckdb", "down", "-v",
                    ],
                    environment=cleanup_environment,
                    check=False,
                )
            for image in ("frontend", "form-api", "sqlite-connector", "duckdb-connector"):
                run(
                    ["docker", "image", "rm", f"{namespace}/datapath-{image}:dev"],
                    environment=environment,
                    check=False,
                    capture=True,
                )
            shutil.rmtree(temporary, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
