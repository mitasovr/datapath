#!/usr/bin/env python3
"""Compile and activate one resource application per runtime instance."""

import argparse
import fcntl
import hashlib
import os
import json
import re
import secrets
import shutil
import socket
import sqlite3
from contextlib import closing, contextmanager, ExitStack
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


def data_path(directory, resource_id):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", resource_id):
        raise ValueError("Invalid resource ID")
    owner = directory / ".runtime" / "existing-database.json"
    if owner.is_symlink():
        raise ValueError("Invalid database owner")
    if owner.is_file():
        if json.loads(owner.read_text())["id"] == resource_id:
            return directory
        return directory / ".runtime" / ".retained" / resource_id
    return directory / resource_id


def check_instance_directory(resource, directory, instance, resource_id):
    """Check all write boundaries before touching active services."""
    if not directory.is_absolute() or directory != directory.resolve():
        raise ValueError("Expected an absolute working directory without symbolic links")
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", instance) or not re.fullmatch(r"[a-z][a-z0-9_]*", resource_id):
        raise ValueError("Invalid instance or resource name")
    state = directory / ".runtime" / instance
    resource = resource.resolve()
    if not resource.is_relative_to(state / "packages") and (
            directory.is_relative_to(resource) or resource.is_relative_to(directory)):
        raise ValueError("Working directory overlaps the resource package")
    if any((parent / ".runtime").is_dir() for parent in directory.parents):
        raise ValueError("Nested working directories are not allowed")
    if any((directory / name).exists() for name in ("runtime.env", "project-binding.json", "project.json")):
        raise ValueError("Cannot reuse a legacy runtime or project as working directory")
    if any(p.parent != state for p in state.parent.glob("*/instance.json")):
        raise ValueError("Working directory belongs to another instance")
    existing = []
    if not (state.parent / "existing-database.json").exists():
        existing = list(directory.glob("*.sqlite"))
        if existing:
            storage = json.loads((resource / "index.json").read_text()).get("storage", {})
            if (storage.get("driver") != "sqlite" or len(existing) != 1
                    or existing[0].name != storage.get("path") or existing[0].is_symlink()
                    or existing[0].stat().st_nlink != 1):
                raise ValueError("Unclaimed working directory contains an unrelated database")
    private = directory / ".runtime-data" / resource_id
    for folder in (state.parent, state, private.parent, private):
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise ValueError("Invalid instance directory")
    data = directory if existing else data_path(directory, resource_id)
    if data != directory and data.is_dir() and any(data.iterdir()) and not (private / "storage.json").is_file():
        raise ValueError("Refusing to claim unmanaged resource data")
    for folder in (data, private, state):
        if folder.resolve() != folder or folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise ValueError("Invalid data or state path")
        if folder != directory and any(folder.rglob(".runtime")):
            raise ValueError("Refusing to claim a nested installation")
        paths = folder.glob("*") if folder in (state, directory) else folder.rglob("*")
        if folder == directory:
            owner = ({"path": existing[0].name} if existing else json.loads((state.parent / "existing-database.json").read_text()))
            allowed = {owner["path"] + ext for ext in ("", "-journal", "-wal", "-shm")}
            if any(p.name not in allowed | {".runtime", ".runtime-data", ".DS_Store"} for p in folder.iterdir()):
                raise ValueError("Unexpected files alongside the existing database")
        # Owner-installed Python environments contain interpreter symlinks.
        if folder == private:
            paths = (p for child in folder.iterdir() for p in
                     ([child] if child.name == "connectors" else [child, *child.rglob("*")])) if folder.is_dir() else ()
        if any(p.is_symlink() or (p.is_file() and p.stat().st_nlink > 1) for p in paths):
            raise ValueError("Instance data cannot contain linked files or directories")
    marker = state / "instance.json"
    if marker.is_file() and json.loads(marker.read_text())["instance"] != instance:
        raise ValueError("Instance identity mismatch")
    return state


def bind_instance(resource, directory, instance, resource_id, store=None):
    state = check_instance_directory(resource, directory, instance, resource_id)
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = {"instance": instance, "resource": resource_id, "source": str(resource.resolve()),
                "revision": secrets.token_hex(16), "store": str(store) if store else None}
    with tempfile.NamedTemporaryFile(mode="w", dir=state, delete=False) as out:
        json.dump(metadata, out)
    os.replace(out.name, state / "instance.json")
    return state


def resource_data_roots(project: Path, state: Path) -> dict[str, Path]:
    project = project.resolve()
    if state.parent.name == ".runtime":
        directory = state.parent.parent
        owner = json.loads((state / "instance.json").read_text())
        resource_id = owner["resource"]
        check_instance_directory(project, directory, state.name, resource_id)
        source = project / "index.json"
        if not source.is_file() or source.is_symlink() or json.loads(source.read_text())["id"] != resource_id:
            raise ValueError("Resource source changed after compilation")
        records = json.loads((state / "compiled/resources.json").read_text())
        if not records or records[-1]["path"] != str(project) or records[-1]["id"] != resource_id:
            raise ValueError("Unexpected resource in the active build")
        return application_storage(project, state, state / "compiled", resource_id)
    manifest = json.loads((project / "project.json").read_text())
    project_id = manifest.get("id")
    if not isinstance(project_id, str) or not project_id:
        raise ValueError("Project manifest requires an id")
    project_data = manifest.get("data")
    if isinstance(project_data, dict) and isinstance(project_data.get("path"), str):
        default_root = resolve_data_path(project, project_data["path"])
    else:
        default_root = (state.parent.parent / "projects" / project_id / "data").resolve()
    # A project binding survives runtime recreation and resource path overrides.
    key = hashlib.sha256(project_id.encode()).hexdigest()
    roots = {"@project": default_root / (".duckdb-" + key)}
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


def project_database(roots):
    root = roots["@project"]
    if root.is_symlink():
        raise ValueError("Invalid managed DuckDB root")
    for name, other in roots.items():
        if name != "@project" and (root.is_relative_to(other) or other.is_relative_to(root)):
            raise ValueError(f"Managed DuckDB directory overlaps {name}")
    return journal_directory(root, "project.duckdb") / "project.duckdb"


def managed_models(state, roots):
    # Project order allows a downstream dbt project to read an earlier schema.
    result = {}
    registry = state / "compiled/duckdb"
    for resource in roots:
        model = registry / (resource + ".json")
        if model.is_file():
            spec = json.loads(model.read_text())
            if managed_duckdb(spec):
                if spec["storage"]["path"] != "project.duckdb" or spec.get("ownerSchema") != "dp_" + resource:
                    raise ValueError("Recompile the DuckDB registry before deployment")
                result[resource] = spec
    return result


def legacy_sources(roots, models):
    sources = {}
    for resource, spec in models.items():
        name = spec["legacyPath"]
        folder = journal_directory(roots[resource], name)
        source = folder / name
        if (any(path != source for path in folder.glob("*.duckdb"))
                or any(folder.glob("*.duckdb.wal"))):
            raise ValueError(f"Unmapped legacy database for {resource}. Reconcile before migration.")
        if source.exists() or Path(str(source) + ".wal").exists():
            if source in sources.values():
                raise ValueError("Duplicate legacy database binding")
            sources[resource] = source
    return sources


def checkpointed(path):
    if path.is_symlink() or not path.is_file() or Path(str(path) + ".wal").exists():
        raise ValueError(f"Expected a checkpointed DuckDB file: {path}")


def build_project(state, models, environment, staged, sources):
    image = f"{environment.get('DATAPATH_IMAGE_NAMESPACE') or 'datapathproject'}/datapath-duckdb-connector:{environment.get('DATAPATH_VERSION') or 'dev'}"
    for resource, spec in models.items():
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            (folder / "mounts.json").write_text(json.dumps(spec))
            if resource == next(reversed(models)):
                # Check all active views once the last provider has been built.
                # Only static bind metadata is needed. Grant files are never mounted.
                checks = folder / "validation"
                checks.mkdir()
                for peer in models.values():
                    binding = {key: peer[key] for key in ("ownerSchema", "rest") if key in peer}
                    (checks / (peer["ownerSchema"] + ".json")).write_text(json.dumps(binding))
            rest_env = ["-e", "REST_MOUNTS=/resource/mounts.json"] if spec.get("rest") else []
            shutil.copytree(state / "compiled/duckdb-dbt" / resource / "dbt", folder / "dbt")
            if resource in sources:
                shutil.copyfile(sources[resource], folder / "legacy.duckdb")
            if staged.exists():
                # Read-only reference for post-dbt journal and peer validation.
                shutil.copyfile(staged, folder / "before.duckdb")
            run(["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
                 "--user", f"{os.getuid()}:{os.getgid()}",
                 "-v", f"{staged.parent}:/db", "-v", f"{folder}:/resource:ro",
                 *rest_env, image, "python3", "/app/scripts/dbt_storage.py", "/db/" + staged.name],
                environment=environment)
            checkpointed(staged)
            proof = staged.parent / ".validated"
            if proof.is_symlink() or not proof.is_file() or proof.read_text() != spec["ownerSchema"]:
                raise ValueError(f"Missing DuckDB validation for {resource}. Rebuild the connector image.")
            proof.unlink()


def deployment_roots(project, state, overrides):
    if overrides and (state / "instance.json").exists():
        raise ValueError("Isolated resource storage cannot be overridden")
    return {**resource_data_roots(project, state), **(overrides or {})}


def deploy_duckdb(project, state, overrides, environment, published=None):
    """Keep the project locked from the first snapshot through atomic publication."""
    if not duckdb_services(state):
        return
    roots = deployment_roots(project, state, overrides)
    models = managed_models(state, roots)
    if not models:
        return
    db = project_database(roots)
    db.parent.mkdir(parents=True, exist_ok=True)
    with (db.parent / ".lock").open("a") as lock, tempfile.TemporaryDirectory(dir=db.parent) as temp:
        fcntl.flock(lock, fcntl.LOCK_EX)
        staged = Path(temp) / db.name
        sources = legacy_sources(roots, models)
        if db.exists() or Path(str(db) + ".wal").exists():
            checkpointed(db)
            receipt = db.parent.parent / "migration/cutover.json"
            if sources:
                migrated = json.loads(receipt.read_text())["sources"] if receipt.is_file() else {}
                for key, path in sources.items():
                    checkpointed(path)
                    if migrated.get(key) != [str(path), digest(path)]:
                        raise ValueError(f"Unreconciled migration input for {key}")
            shutil.copyfile(db, staged)
        elif sources or (db.parent.parent / "migration").exists():
            raise ValueError("Existing DuckDB data requires explicit offline migration")
        build_project(state, models, environment, staged, {})
        if published is not None:
            fingerprint = digest(staged)
        os.replace(staged, db)
        if published is not None:
            published[db] = fingerprint


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def migrate_duckdb(project, state, environment, *, rollback=False):
    """Offline only. Originals stay intact, and no changed database is overwritten."""
    roots = resource_data_roots(project, state)
    models = managed_models(state, roots)
    db = project_database(roots)
    sources = legacy_sources(roots, models)
    if not sources:
        raise ValueError("No legacy DuckDB files found")
    db.parent.mkdir(parents=True, exist_ok=True)
    backup = db.parent.parent / "migration"
    receipt = backup / "cutover.json"
    if backup.is_symlink() or receipt.is_symlink():
        raise ValueError("Invalid migration backup path")
    with ExitStack() as stack:
        for directory in sorted({db.parent, *(p.parent for p in sources.values())}):
            lock = stack.enter_context((directory / ".lock").open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for path in sources.values():
            checkpointed(path)
        inventory = {key: [str(path), digest(path)] for key, path in sources.items()}
        if receipt.exists():
            record = json.loads(receipt.read_text())
            if record["sources"] != inventory:
                raise ValueError("Legacy source set changed. Reconcile before migration or rollback.")
        else:
            record = None
        if db.exists() or Path(str(db) + ".wal").exists():
            checkpointed(db)
            if not record or digest(db) != record["sha256"]:
                raise ValueError("Project database changed. Preserve and reconcile new writes before rollback.")
            if rollback:
                # The original inputs are still in place. Retain the combined file too.
                os.replace(db, backup / ("rolled-back-" + secrets.token_hex(8) + ".duckdb"))
            return db
        if rollback:
            if not record:
                raise ValueError("No verified migration to roll back")
            return db
        backup.mkdir(mode=0o700, exist_ok=True)
        snapshots = {}
        for key, path in sources.items():
            dest = backup / (key + "-" + inventory[key][1] + ".duckdb")
            if not dest.exists():
                with tempfile.NamedTemporaryFile(dir=backup, delete=False) as copy:
                    with path.open("rb") as stream:
                        shutil.copyfileobj(stream, copy)
                os.replace(copy.name, dest)
            if dest.is_symlink() or digest(dest) != inventory[key][1]:
                raise ValueError("Invalid migration backup")
            snapshots[key] = dest
        with tempfile.TemporaryDirectory(dir=db.parent) as temp:
            staged = Path(temp) / db.name
            build_project(state, models, environment, staged, snapshots)
            for key, path in sources.items():
                checkpointed(path)
                if digest(path) != inventory[key][1]:
                    raise ValueError("Legacy database changed during migration")
            with tempfile.NamedTemporaryFile(mode="w", dir=backup, delete=False) as out:
                json.dump({"sources": inventory, "sha256": digest(staged)}, out)
                out.flush()
                os.fsync(out.fileno())
            os.replace(out.name, receipt)
            os.replace(staged, db)
    return db


def private_connection_mounts(project, state, roots):
    mounts = []
    for resource_id, root in roots.items():
        if resource_id == "@project":
            continue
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
        if not (state / "instance.json").exists() and manifest.is_file():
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
    roots = deployment_roots(project, state, overrides)
    volumes = []
    if duckdb_services(state) and "@project" in roots and roots["@project"].exists():
        project_database(roots)
    grants = private_connection_mounts(project, state, roots)
    duckdb_volumes = [dict(mount, read_only=True) for mount in grants]
    managed = False
    for resource_id, root in sorted(roots.items()):
        if resource_id == "@project":
            continue
        registry = state / "compiled/duckdb" / (resource_id + ".json")
        if registry.is_file():
            spec = json.loads(registry.read_text())
            storage = spec["storage"]
            if managed_duckdb(spec):
                if not managed:
                    directory = project_database(roots).parent
                    directory.mkdir(parents=True, exist_ok=True)
                    managed = True
                    duckdb_volumes.append({"type": "bind", "source": str(directory),
                                           "target": "/databases/project"})
            elif "path" in storage:
                path = root / storage["path"]
                if path.resolve().parent != root.resolve() or path.is_symlink() or not path.is_file():
                    raise ValueError(f"Expected an existing DuckDB file in {root}")
                duckdb_volumes.append({"type":"bind", "source":str(path),
                                       "target":f"/databases/{resource_id}.duckdb", "read_only":True})
            continue
        root.mkdir(parents=True, exist_ok=True)
        if state.parent.name == ".runtime" and not (state / "compiled/dbt" / resource_id / "storage.json").exists():
            continue
        volumes.append({
            "type": "bind",
            "source": str(root),
            "target": f"/data/{resource_id}",
        })
        if state.parent.name == ".runtime" and root == state.parent.parent:
            # SQLite sidecars must share the directory with the original file.
            # Mask all instance metadata and other retained databases in both readers.
            for hidden in (".runtime", ".runtime-data"):
                volumes.append({"type": "tmpfs", "target": f"/data/{resource_id}/{hidden}"})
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
    if (state / "instance.json").exists():
        raise ValueError("Change the gateway port with restart --port and the explicit application paths")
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


def normalize_base_path(value):
    if not isinstance(value, str) or not re.fullmatch(r"(/[A-Za-z0-9_-]+)*/?", value):
        raise ValueError("Expected a base path such as / or /apps/news")
    return value.rstrip("/")


def runtime_endpoint(env_file):
    settings = environment_values(env_file)
    return "http://127.0.0.1:" + settings["DATAPATH_GRAPHQL_PORT"] + normalize_base_path(
        settings.get("DATAPATH_BASE_PATH", "")
    )


def runtime_context(state, instance):
    env_file = state / "runtime.env"
    ensure_environment(state, env_file)
    environment = os.environ.copy()
    environment["DATAPATH_STATE_DIR"] = str(state)
    settings = environment_values(env_file)
    environment["DATAPATH_GRAPHQL_PORT"] = settings["DATAPATH_GRAPHQL_PORT"]
    environment["DATAPATH_BASE_PATH"] = normalize_base_path(settings.get("DATAPATH_BASE_PATH", ""))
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
        roots = deployment_roots(project, state, overrides)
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
    owner = json.loads((state / "instance.json").read_text())["resource"]
    configuration.write_text(json.dumps({
        "private": str(state.parent.parent / ".runtime-data" / owner),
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


def graphql_request(endpoint, query, variables=None):
    payload = {"query": query}
    if variables is not None:
        payload["variables"] = variables
    request = Request(
        endpoint + "/graphql",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def smoke_test(env_file, compiled):
    endpoint = runtime_endpoint(env_file)
    last_result = None
    for _ in range(12):
        try:
            last_result = graphql_request(endpoint, "query { __typename }")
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
                            endpoint, query["document"], query["smokeVariables"]
                        )
                    else:
                        last_result = graphql_request(endpoint, query["document"])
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


def start_runtime(project, state, instance, *, prepare_images=None, published=None):
    if (state.parent.name != ".runtime" or state.name != instance
            or not (state / "instance.json").is_file() or not (state / "runtime.env").is_file()):
        raise ValueError("Start requires a validated resource instance and explicit launch settings")
    stop_resource_events(state)
    # Retire an optional reader when the last DuckDB resource is removed.
    previous = state / "storage.compose.json"
    if not duckdb_services(state) and previous.is_file():
        storage = json.loads(previous.read_text())
        if storage.get("x-datapath-duckdb") or "duckdb-connector" in storage["services"]:
            _, environment, compose = runtime_context(state, instance)
            run(compose + ["--profile", "duckdb", "stop", "duckdb-connector"], environment=environment)
    configure_resource_storage(project, state)
    resources = deploy_storage(project, state, None)
    env_file, environment, compose = runtime_context(state, instance)
    if prepare_images == "build":
        run(compose + ["build", *LOCAL_IMAGE_SERVICES, *duckdb_services(state)], environment=environment)
    elif prepare_images == "pull":
        run(compose + ["pull", *LOCAL_IMAGE_SERVICES, *duckdb_services(state)], environment=environment)
    deploy_duckdb(project, state, None, environment, published)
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
    start_resource_events(state, resources, compose, environment)
    print(f"Datapath data runtime is ready at {runtime_endpoint(env_file)}/graphql")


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
            if not managed_duckdb(spec):
                continue
            db = project_database(roots)
            databases["@project"] = StorageDatabase(Path("duckdb") / db.name, db, "duckdb")
            break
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
            key = "@project" if mount["target"] == "/databases/project" else Path(mount["target"]).name
            roots[key] = Path(mount["source"]).resolve().parent
    for mount in services["form-api"]["volumes"]:
        if not mount["target"].startswith("/data/"):
            continue
        source = Path(mount["source"]).resolve()
        roots[Path(mount["target"]).name] = source.parent if mount["source"] in readers else source
    return roots


def restore_promotion_databases(database_backups, published):
    for database, (driver, snapshot) in database_backups.items():
        if driver == "duckdb":
            # A failed build never published its staged file. After publication,
            # refuse to discard any WAL or commit accepted before a failed probe.
            if database not in published:
                continue
            with (database.parent / ".lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                checkpointed(database)
                if digest(database) != published[database]:
                    raise ValueError("DuckDB changed after deployment. Reconcile writes before restoration.")
                if snapshot is None:
                    database.unlink()
                else:
                    with tempfile.TemporaryDirectory(dir=database.parent) as temp:
                        staged = Path(temp) / database.name
                        shutil.copy2(snapshot, staged)
                        os.replace(staged, database)
        elif snapshot is not None:
            backup_sqlite(snapshot, database)
        else:
            for suffix in ("", "-journal", "-wal", "-shm"):
                database.with_name(database.name + suffix).unlink(missing_ok=True)


class RecoveryError(RuntimeError):
    pass


@contextmanager
def activate_application(state, source, candidate, roots, *, prepare_images=None, probe=None, running=True):
    """Retain the previous build and a consistent snapshot until the new gateway passes."""
    instance = state.name
    active = state / "compiled"
    backup = state / "management-recovery"
    binding = state / "instance.json"
    previous = json.loads(binding.read_text()) if binding.exists() else None
    paths = storage_databases(candidate, roots)
    backup.mkdir(mode=0o700)
    snapshots = {}
    published = {}
    attempted = False
    saved = ("instance.json", "runtime.env", "storage.compose.json", "engine/open_dd.json")
    for name in saved:
        if (state / name).is_file():
            (backup / name).parent.mkdir(exist_ok=True)
            shutil.copy2(state / name, backup / name)
    try:
        if previous and running:
            stop_runtime(state, instance)
        for i, entry in enumerate(paths.values()):
            snapshot = None
            if entry.path.exists():
                snapshot = backup / f"{i}.snapshot"
                backup_database(entry.path, snapshot, entry.driver)
            snapshots[entry.path] = (entry.driver, snapshot)
        (backup / "databases.json").write_text(json.dumps({
            str(db): file.name if file else None for db, (_, file) in snapshots.items()
        }))
        if active.exists():
            active.rename(backup / "previous")
        candidate.rename(active)
        yield
        attempted = True
        start_runtime(source, state, instance, prepare_images=prepare_images, published=published)
        if probe:
            probe(json.loads((active / "frontend/revision.json").read_text()))
    except BaseException as error:
        try:
            if attempted:
                stop_runtime(state, instance)
                restore_promotion_databases(snapshots, published)
            if (backup / "previous").exists():
                remove_tree(active)
                (backup / "previous").rename(active)
            elif not previous and not candidate.exists():
                remove_tree(active)
            for name in saved:
                if (backup / name).exists():
                    shutil.copy2(backup / name, state / name)
                else:
                    (state / name).unlink(missing_ok=True)
            if previous and running:
                start_runtime(Path(previous["source"]), state, instance)
        except Exception as recovery_error:
            raise RecoveryError("Recovery incomplete. Inspect management-recovery before further writes") from recovery_error
        shutil.rmtree(backup)
        raise RuntimeError(f"Application activation failed: {error}") from error
    shutil.rmtree(backup)


def application_storage(source, state, compiled, key, *, register=False):
    """Pin retained storage to a package identity and its declared format."""
    directory = state.parent.parent
    check_instance_directory(source, directory, state.name, key)
    private = directory / ".runtime-data" / key
    definition = json.loads((source / "index.json").read_text())
    storage = definition.get("storage", {})
    owner = state.parent / "existing-database.json"
    if not owner.exists() and any(directory.glob("*.sqlite")):
        if register:
            with owner.open("x") as out:
                json.dump({"id": key, "path": storage["path"]}, out)
        data = directory
    else:
        data = data_path(directory, key)
    expected = {"id": key, "directory": str(data.relative_to(directory)), "driver": storage.get("driver"), "path": storage.get("path")}
    marker = private / "storage.json"
    if marker.is_file() and json.loads(marker.read_text()) != expected:
        raise ValueError("Retained database configuration requires migration")
    records = json.loads((compiled / "resources.json").read_text())
    roots = {}
    for item in records:
        name = item["id"]
        if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
            raise ValueError("Invalid dependency ID")
        location = Path(item["path"])
        if name != key and (directory.is_relative_to(location) or location.is_relative_to(directory)):
            raise ValueError("Dependency and work directory overlap")
        folder = data if name == key else state.parent / ".dependencies" / key / name
        if folder.resolve() != folder:
            raise ValueError("Linked resource data is not allowed")
        roots[name] = folder
    if register and not marker.exists():
        private.mkdir(mode=0o700, parents=True, exist_ok=True)
        with marker.open("x") as out:
            json.dump(expected, out)
    return {**roots, "@project": private}


def launch_application(source, state, instance, base_path, store, port, prepare_images, running):
    sys.path.insert(0, str(RUNTIME.parent / "cli"))
    from validation import validate_application
    from compile_resources import compile_application
    base = normalize_base_path(base_path)
    if state.parent.name != ".runtime" or state.name != instance:
        raise ValueError("Expected the selected instance working directory")
    if not 1 <= port <= 65535:
        raise ValueError("Expected a valid port")
    if store.is_relative_to(state.parent.parent) or state.parent.parent.is_relative_to(store):
        raise ValueError("Resource store and working directory must be separate")
    report, key = validate_application(source, store)
    if report.errors:
        raise ValueError(next(d.message for d in report.diagnostics if d.severity == "error"))
    directory = state.parent.parent
    check_instance_directory(source, directory, instance, key)
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (state.parent / ".activation.lock").open("a") as lock, tempfile.TemporaryDirectory(dir=state) as temp:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (state / "management-recovery").exists():
            raise ValueError("Pending recovery. Inspect management-recovery before starting")
        staged = Path(temp) / "compiled"
        compile_application(source, staged, key, instance, store)
        roots = application_storage(source, state, staged, key)
        env_file = state / "runtime.env"
        current = environment_values(env_file) if env_file.exists() else {}
        if not (running and str(port) == current.get("DATAPATH_GRAPHQL_PORT")) and not port_available(port):
            raise ValueError(f"Port {port} is already in use")
        with activate_application(state, source, staged, roots, prepare_images=prepare_images, running=running):
            env_file.touch(mode=0o600)
            set_environment_value(env_file, "DATAPATH_GRAPHQL_PORT", port)
            set_environment_value(env_file, "DATAPATH_BASE_PATH", base)
            application_storage(source, state, state / "compiled", key, register=True)
            bind_instance(source, directory, instance, key, store)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=["compile", "migrate-duckdb", "rollback-duckdb", "start", "stop", "status", "logs", "config-port"],
    )
    parser.add_argument("--project", type=Path)
    parser.add_argument("--resource", type=Path)
    parser.add_argument("--resource-store", type=Path)
    parser.add_argument("--running", action="store_true")
    parser.add_argument("--base-path", default="/")
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--instance", help="Required for all actions except offline compilation")
    image_mode = parser.add_mutually_exclusive_group()
    image_mode.add_argument("--build-images", action="store_true")
    image_mode.add_argument("--pull-images", action="store_true")
    parser.add_argument("--service", choices=[*EXPECTED_RUNTIME_SERVICES, "duckdb-connector", "rest-setup"])
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--tail", type=int, default=200)
    parser.add_argument("--port", type=int)
    parser.add_argument("--json", action="store_true", dest="json_output")
    args = parser.parse_args()
    if args.action != "compile" and not args.instance:
        parser.error(f"{args.action} requires --instance")
    state = args.state.resolve()
    if args.action == "start":
        if not args.resource or not args.resource_store or not args.port or args.project or args.state.absolute() != state:
            parser.error("Start requires --resource and a dedicated instance state")
        return launch_application(args.resource.resolve(), state, args.instance, args.base_path, args.resource_store.resolve(), args.port,
                                  "build" if args.build_images else "pull" if args.pull_images else None, args.running)
    if args.action in {"compile", "migrate-duckdb", "rollback-duckdb"}:
        if not args.project:
            parser.error("Offline project command requires --project")
        project = args.project.resolve()
        if args.action == "compile":
            if (state / "instance.json").exists():
                parser.error("Cannot overwrite a runtime instance")
            return compile_resources(project, state / "compiled")

    if args.action == "status":
        env_file = state / "runtime.env"
        if env_file.exists():
            _, environment, command = runtime_context(state, args.instance)
            compose = observe_compose(command, environment)
            endpoint = runtime_endpoint(env_file)
        else:
            compose = {
                "available": True,
                "services": [],
                "diagnostic": "Instance has no runtime environment",
            }
            endpoint = "http://127.0.0.1:3281"
        report = classify_runtime_status(args.instance, endpoint, compose, probe_gateway(endpoint), duckdb_services(state) + setup_services_for_status(state))
        if (state / "instance.json").is_file():
            owner = json.loads((state / "instance.json").read_text())
            report.update(workDir=str(state.parent.parent), resource=owner["resource"], resourceStore=owner["store"])
        print_runtime_status(report, args.json_output)
        raise SystemExit(status_exit_code(report))

    if args.action in {"migrate-duckdb", "rollback-duckdb"}:
        binding = json.loads((state / "project-binding.json").read_text())
        if "root" in binding or state.name != args.instance or Path(binding["path"]).resolve() != project:
            raise ValueError("Migration requires the bound project and instance")
        env_file = state / "runtime.env"
        environment = dict(os.environ, DATAPATH_STATE_DIR=str(state))
        observed = observe_compose(compose_command(env_file, args.instance), environment)
        endpoint = "http://127.0.0.1:" + environment_values(env_file)["DATAPATH_GRAPHQL_PORT"]
        report = classify_runtime_status(args.instance, endpoint, observed, probe_gateway(endpoint))
        if report["state"] != "stopped":
            raise ValueError("Migration requires a confirmed stopped runtime")
        with tempfile.TemporaryDirectory(dir=state.parent) as temp:
            compile_resources(project, Path(temp) / "compiled")
            print(migrate_duckdb(project, Path(temp), environment, rollback=args.action == "rollback-duckdb"))
        return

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

if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
