"""Authenticated replacement of the current application, independent of user sources."""
import fcntl
import json
from pathlib import Path
import shutil
import sys
import tempfile
import uuid

from resource_package import Problem, needs_backend, unpack
from validation import validate_application

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data/scripts"))
import manage
from compile_resources import compile_application
from management_backend import activation


def read(path):
    return json.loads(path.read_text())


class Store:
    def __init__(self, state, base_url):
        self.state = state
        self.work = state.parent.parent
        self.active = state / "compiled"
        self.instance = state.name
        self.base_url = base_url.rstrip("/")
        self.trusted_backend = False
        self.probe = None
        if state.parent.name != ".runtime" or self.binding["instance"] != self.instance:
            raise ValueError("Expected a resource instance")

    @property
    def binding(self):
        return read(self.state / "instance.json")

    def catalog(self):
        owner = self.binding
        key = owner["resource"]
        return {key: {"id": key, "revision": owner["revision"], "url": self.base_url + "/"}}

    def check(self, key, match, create, delete):
        if (self.state / "management-recovery").exists():
            raise Problem(503, "Pending backend recovery")
        if create is not None:
            raise Problem(400, "Only replacement is supported")
        if not match:
            raise Problem(428, "Supply the current application If-Match")
        if match != '"' + self.binding["revision"] + '"':
            raise Problem(412, "Resource revision changed")

    def delete_data(self, key):
        private = self.work / ".runtime-data" / key
        if any(read(p)["resource"] == key for p in self.state.parent.glob("*/instance.json")):
            raise Problem(409, "Cannot delete active runtime data")
        marker = private / "storage.json"
        if not marker.is_file():
            raise Problem(404, "No retained resource data")
        try:
            manage.check_instance_directory(Path(self.binding["source"]), self.work, self.instance, key)
            data = manage.data_path(self.work, key)
            info = read(marker)
            if info["id"] != key or info["directory"] != str(data.relative_to(self.work)):
                raise ValueError("Storage registration mismatch")
        except ValueError as exc:
            raise Problem(409, str(exc)) from exc
        peers = self.state.parent / ".dependencies" / key
        if peers.resolve() != peers or any(peers.rglob(".runtime")):
            raise Problem(409, "Invalid dependency storage")
        if data == self.work:
            name = info["path"]
            if not name or Path(name).name != name or not name.endswith(".sqlite"):
                raise Problem(409, "Invalid database registration")
            for suffix in ("", "-journal", "-wal", "-shm"):
                (data / (name + suffix)).unlink(missing_ok=True)
        elif data.exists():
            shutil.rmtree(data)
        if peers.exists():
            shutil.rmtree(peers)
        shutil.rmtree(private)
        return 200, {"deleted": key}

    def apply(self, key, body, match, create, delete, validate, install=None):
        with (self.state.parent / ".activation.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not validate:
                self.check(key, match, create, delete)
            if delete:
                return self.delete_data(key)
            packages = self.state / "packages"
            if packages.is_symlink():
                raise Problem(409, "Invalid package directory")
            packages.mkdir(mode=0o700, exist_ok=True)
            source = packages / uuid.uuid4().hex
            try:
                unpack(body, source, key, trusted=self.trusted_backend)
                with tempfile.TemporaryDirectory(dir=self.state) as tmp:
                    return self.replace(key, source, Path(tmp) / "compiled", validate)
            finally:
                if str(source) != self.binding["source"]:
                    shutil.rmtree(source, ignore_errors=True)

    def replace(self, key, source, candidate, validate):
        old = self.binding
        previous = Path(old["source"])
        if not self.trusted_backend:
            if (self.active / "duckdb").is_dir() or any(
                needs_backend(read(Path(record["path"]) / "index.json"))
                for record in read(self.active / "resources.json")
            ):
                raise Problem(422, "Replacing a backend requires serve --trusted-backend")
        store = Path(old["store"])
        report, root = validate_application(source, store)
        if report.errors:
            issue = next(d for d in report.diagnostics if d.severity == "error")
            raise Problem(422, issue.message, Path(issue.file).name)
        if not self.trusted_backend:
            from contracts.resource_graph import application_packages
            if any(needs_backend(index, directory) for directory, index in application_packages(source, store)):
                raise Problem(422, "Backend dependencies require serve --trusted-backend")
        try:
            compile_application(source, candidate, key, self.instance, store)
        except (ValueError, KeyError, OSError) as exc:
            raise Problem(422, str(exc)) from exc
        try:
            roots = manage.application_storage(source, self.state, candidate, key)
            manage.storage_databases(candidate, roots)
        except ValueError as exc:
            raise Problem(409, str(exc)) from exc
        if validate:
            return 200, {"valid": True, "id": root}
        manage.application_storage(previous, self.state, self.active, old["resource"], register=True)
        with activation(self, source, candidate, roots):
            manage.application_storage(source, self.state, self.active, key, register=True)
            manage.bind_instance(source, self.work, self.instance, key, store)
        if previous.parent == self.state / "packages" and len(previous.name) == 32:
            shutil.rmtree(previous, ignore_errors=True)
        return 200, self.catalog()[key]
