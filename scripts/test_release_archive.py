#!/usr/bin/env python3
"""Verify an installed release archive with published-style local images."""

from __future__ import annotations

import argparse
import ast
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import Request, urlopen
from uuid import uuid4
from test_docker_acceptance import banking_smoke_test, inventory_smoke_test, require_stopped


REPOSITORY = Path(__file__).resolve().parents[1]


def cli_version():
    tree = ast.parse((REPOSITORY / "runtime/cli/datapath.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "VERSION":
                    return ast.literal_eval(node.value)
    raise RuntimeError("VERSION was not found in runtime/cli/datapath.py")


def run(command, *, environment=None, check=True, capture=False, cwd=REPOSITORY):
    return subprocess.run(
        command,
        cwd=cwd,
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    version_number = cli_version()
    temporary = Path(tempfile.mkdtemp(prefix="datapath-release-acceptance-"))
    archive = temporary / f"datapath-{version_number}.tar.gz"
    install_root = temporary / f"datapath-{version_number}"
    data_home = temporary / "data"
    project = temporary / "work/examples/ui-vega"
    instance = "release-" + uuid4().hex[:12]
    namespace = "datapath-" + instance
    port = free_port()
    dockerfiles = {
        "datapath-steampipe": "runtime/data/steampipe/Dockerfile",
        "datapath-frontend": "runtime/frontend/Dockerfile",
        "datapath-form-api": "runtime/rust/form-api.Dockerfile",
        "datapath-sqlite-connector": "runtime/frontend/apps/sqlite-connector/Dockerfile",
    }
    images = {f"{namespace}/{name}:{version_number}": path for name, path in dockerfiles.items()}
    environment = os.environ.copy()
    environment.update({
        "DATAPATH_DATA_HOME": str(data_home),
        "DATAPATH_IMAGE_NAMESPACE": namespace,
        "DATAPATH_VERSION": version_number,
    })

    try:
        run([
            sys.executable,
            str(REPOSITORY / "scripts/build_release_archive.py"),
            "--version", version_number,
            "--output", str(archive),
        ])
        with tarfile.open(archive) as source:
            source.extractall(temporary, filter="data")
        if (install_root / ".git").exists():
            raise RuntimeError("Release installation unexpectedly contains Git metadata")
        shutil.copytree(install_root / "examples/ui-vega", project)

        for image, dockerfile in images.items():
            run(["docker", "build", "-f", dockerfile, "-t", image, "."], cwd=install_root)

        cli = [sys.executable, str(install_root / "runtime/cli/datapath.py")]
        version = run(cli + ["--version"], environment=environment, capture=True).stdout.strip()
        if version != f"datapath {version_number}":
            raise RuntimeError(f"Unexpected installed CLI version: {version}")
        agent_project = temporary / "agent-project"
        agent_project.mkdir()
        run(cli + [
            "agent", "install", "codex", "--scope", "project",
            "--project", str(agent_project), "--yes",
        ], environment=environment)
        agent_status = run(cli + [
            "agent", "status", "codex", "--scope", "project",
            "--project", str(agent_project), "--json",
        ], environment=environment, capture=True)
        if not json.loads(agent_status.stdout)["agents"][0]["managed"]:
            raise RuntimeError("Installed release skill is not reported as managed")
        run(cli + [
            "agent", "uninstall", "codex", "--scope", "project",
            "--project", str(agent_project), "--yes",
        ], environment=environment)
        (data_home / "instances" / instance).mkdir(parents=True)
        run(cli + ["config", "set", "port", str(port), "--instance", instance], environment=environment)
        require_stopped(cli, instance, environment)
        run(cli + ["start", "--project", str(project), "--instance", instance], environment=environment)
        graphql_smoke_test(port)
        print("PASS archive-install")
        inventory_smoke_test(port, project)
        print("PASS inventory")
        banking_smoke_test(port)
        print("PASS banking")
        run(cli + ["status", "--instance", instance], environment=environment)
        print(f"Release archive acceptance passed on port {port}.")
        return 0
    finally:
        cli_path = install_root / "runtime/cli/datapath.py"
        if cli_path.exists():
            run(
                [sys.executable, str(cli_path), "stop", "--instance", instance],
                environment=environment,
                check=False,
            )
        state = data_home / "instances" / instance
        env_file = state / "runtime.env"
        compose = install_root / "runtime/data/compose.yaml"
        if env_file.exists() and compose.exists():
            cleanup_environment = environment.copy()
            cleanup_environment["DATAPATH_STATE_DIR"] = str(state)
            run([
                "docker", "compose", "--project-name", f"datapath-{instance}",
                "--env-file", str(env_file), "-f", str(compose), "down", "-v",
            ], environment=cleanup_environment, check=False)
        if not args.keep:
            for image in images:
                run(["docker", "image", "rm", image], check=False, capture=True)
            shutil.rmtree(temporary, ignore_errors=True)
        else:
            print(f"Keeping release acceptance environment at {temporary}")


if __name__ == "__main__":
    raise SystemExit(main())
