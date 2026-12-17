"""Stage a UI release against the bound project and activate it on the bound instance."""
from contextlib import ExitStack
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import uuid

from project_binding import ProjectBinding
from project_resources import ProjectResources
from resource_package import Problem, files_for, needs_backend, release_names, unpack
from source_watcher import write_json_atomic
from validation import validate_project

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data/scripts"))
from compile_resources import compile_project, compile_frontend_resource
from management_backend import activation, activate_compiled, validate_backend


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def backend(root):
    return {p.relative_to(root): digest(p) for p in root.rglob("*")
            if p.is_file() and p.relative_to(root).parts[0] != "frontend"
            and p.relative_to(root).as_posix() not in ("resources.json", ".compile-cache.json")}


def check_compiled(active, candidate, changed_id, backend_release):
    # resources.json contains binding paths, which differ in the staging view.
    if not backend_release and backend(active) != backend(candidate):
        raise Problem(409, "Backend changes require a runtime restart")
    old, new = active / "frontend", candidate / "frontend"
    if (old / "root-redirect.conf").read_bytes() != (new / "root-redirect.conf").read_bytes():
        raise Problem(409, "Cannot change the default route")

    def siblings(front):
        index = read(front / "index.json")
        return {r["id"]: (r, digest(front / r["file"])) for r in index["resources"]
                if r["id"] != changed_id}

    if siblings(old) != siblings(new):
        raise Problem(409, "Other resources have unpublished changes")


def install_frontend(active, candidate, rollback):
    """Keep immutable snapshots for in-flight readers. Commit the pointer last."""
    front = active / "frontend"
    new = candidate / "frontend"
    pointer = read(new / "revision.json")
    snapshot = Path(pointer["index"]).parent
    destination = front / snapshot
    if not destination.exists():
        pending = destination.with_suffix(".pending")
        shutil.rmtree(pending, ignore_errors=True)
        shutil.copytree(new / snapshot, pending)
        pending.rename(destination)
    removed = {entry["file"] for entry in read(front / "index.json")["resources"]}
    removed.difference_update(entry["file"] for entry in read(new / "index.json")["resources"])
    for name in removed:
        obsolete = front / name
        rollback.callback(obsolete.write_bytes, obsolete.read_bytes())
        obsolete.unlink()
    for name in ["resources.json", "frontend/index.json", *[
            "frontend/" + item["file"] for item in read(new / "index.json")["resources"]]]:
        path = active / name
        payload = (candidate / name).read_bytes()
        if path.exists():
            before = path.read_bytes()
            if before == payload:
                continue
            rollback.callback(path.write_bytes, before)
        else:
            rollback.callback(path.unlink, missing_ok=True)
        path.write_bytes(payload)
    write_json_atomic(front / "revision.json", pointer)


class Store:
    def __init__(self, state, base_url):
        self.probe = None
        self.trusted_backend = False
        self.state = state
        self.url = base_url.rstrip("/")
        binding = ProjectBinding(state)
        self.project = binding.project()
        self.resources = ProjectResources(self.project)
        self.active = state / "compiled"
        self.tags = state / "management-tags.json"
        if binding.read()["watch"]:
            raise RuntimeError("Disable automatic source watching before serving")
        if not (self.active / "frontend/revision.json").is_file():
            raise RuntimeError("Start the bound instance first")

    def catalog(self):
        front = self.active / "frontend"
        pointer = read(front / "revision.json")
        index = read(front / pointer["index"])
        tags = read(self.tags) if self.tags.exists() else {}
        result = {}
        for entry in index["resources"]:
            key = entry["id"]
            material = [entry["prefix"], digest(front / entry["file"]), tags.get(key)]
            tag = hashlib.sha256(json.dumps(material).encode()).hexdigest()
            result[key] = {"id": key, "url": self.url + "/" + entry["prefix"],
                           "prefix": entry["prefix"], "revision": tag, "isDefault": entry["isDefault"]}
        return result

    def check(self, key, match, create, delete):
        old = self.catalog().get(key)
        if not match and not create:
            raise Problem(428, "Supply If-Match or If-None-Match: *")
        if create and (match or create != "*" or delete):
            raise Problem(400, "Invalid precondition")
        if (create and old) or (match and (not old or match != '"' + old["revision"] + '"')):
            raise Problem(412, "Resource revision changed")
        return old

    def check_disk(self, target, key, previous):
        front = self.active / "frontend"
        index = read(front / read(front / "revision.json")["index"])
        item = next(r for r in index["resources"] if r["id"] == key)
        deployed = read(front / item["file"])
        try:
            local = compile_frontend_resource(target, read(target / "index.json"))
        except (OSError, ValueError, KeyError) as exc:
            raise Problem(409, "Unable to verify local resource") from exc
        if previous["prefix"] != item["prefix"] or any(
                deployed.get(field) != local.get(field) for field in ("ui", "queries", "routes")):
            raise Problem(409, "Resource has unpublished local edits")

    def apply(self, key, body, match, create, delete, validate, install):
        if (self.state / "management-recovery").exists():
            raise Problem(503, "Pending backend recovery")
        old = self.catalog().get(key) if validate else self.check(key, match, create, delete)
        original = self.resources.path.read_bytes()
        manifest = json.loads(original)
        bindings = self.resources.resources(manifest)
        previous = next((r for r in bindings if r["id"] == key), None)
        if bool(previous) != bool(old):
            raise Problem(409, "Reconcile the project with the active instance first")
        if delete and previous["isDefault"]:
            raise Problem(409, "Cannot delete the default resource")
        relative = f"resources/{key}"
        target = self.project / relative
        if target.resolve() != target or (previous and previous["path"] != relative):
            raise Problem(409, "Linked resources are read-only")
        if not previous and target.exists():
            raise Problem(409, "Resource directory already exists")
        backend_release = False
        if previous:
            current_index = read(target / "index.json")
            current_files = files_for(current_index, release_names(target), trusted=self.trusted_backend)
            backend_release = needs_backend(current_index)
            for path in target.rglob("*"):
                if path.is_symlink() or not (path.is_dir() or path.is_file()):
                    raise Problem(409, "Unsupported local files")
            self.check_disk(target, key, previous)
            extras = {p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()} - current_files
            if delete and extras:
                raise Problem(409, "Local source files would be lost")
        if delete:
            manifest["resources"] = [r for r in manifest["resources"] if r["path"] != relative]
        elif not previous:
            manifest["resources"].append({"path": relative, "prefix": key})

        with tempfile.TemporaryDirectory(prefix=".release-", dir=self.project) as directory:
            work = Path(directory)
            staged = work / "package"
            if not delete:
                index = unpack(body, staged, key, trusted=self.trusted_backend)
                backend_release = backend_release or needs_backend(index)
            view = deepcopy(manifest)
            def absolute_data(binding):
                if "data" in binding:
                    binding["data"]["path"] = str(self.project / binding["data"]["path"])

            absolute_data(view)
            for entry in view["resources"]:
                absolute_data(entry)
                entry["path"] = str(staged if entry["path"] == relative else self.project / entry["path"])
            (work / "project.json").write_text(json.dumps(view))
            candidate = work / "compiled"
            try:
                report = validate_project(work)
                if report.errors:
                    issue = next(x for x in report.diagnostics if x.severity == "error")
                    raise Problem(422, issue.code + ": " + issue.message.replace(str(work), "."),
                                  Path(issue.file).name)
                compile_project(work, candidate)
            except (ValueError, KeyError, TypeError, RecursionError, AttributeError) as exc:
                raise Problem(422, "Invalid resource declaration") from exc
            check_compiled(self.active, candidate, key, backend_release)
            paths_to_backup = None
            if backend_release:
                baseline = work / "baseline"
                compile_project(self.project, baseline)
                if backend(baseline) != backend(self.active):
                    raise Problem(409, "Backend has unpublished local edits")
                paths_to_backup = validate_backend(self, candidate, work, key)
            if validate:
                return 200, {"valid": True, "id": key}
            paths = [r["path"] for r in manifest["resources"]]
            records = read(candidate / "resources.json")
            for record, path in zip(records, paths, strict=True):
                record["path"] = path
            write_json_atomic(candidate / "resources.json", records)
            if previous and not delete:
                for name in extras:
                    if (staged / name).exists():
                        raise Problem(409, "Release would overwrite local sources")
                    (staged / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target / name, staged / name)
            self.check(key, match, create, delete)
            if original != self.resources.path.read_bytes():
                raise Problem(409, "Project changed during validation")
            if previous:
                self.check_disk(target, key, previous)
            target.parent.mkdir(exist_ok=True)
            with activation(self, paths_to_backup) as start, ExitStack() as rollback:
                if previous:
                    target.rename(work / "old")
                    rollback.callback(os.replace, work / "old", target)
                if not delete:
                    staged.rename(target)
                    rollback.callback(shutil.rmtree, target)
                for file, value in [(self.resources.path, manifest), (self.tags, {
                        **(read(self.tags) if self.tags.exists() else {}), key: uuid.uuid4().hex})]:
                    if file.exists():
                        rollback.callback(file.write_bytes, file.read_bytes())
                    else:
                        rollback.callback(file.unlink, missing_ok=True)
                    write_json_atomic(file, value)
                pointer = self.active / "frontend/revision.json"
                if start:
                    activate_compiled(self, candidate, start)
                else:
                    rollback.callback(write_json_atomic, pointer, read(pointer))
                    install(self.active, candidate, rollback)
                if self.probe:
                    prefix = previous["prefix"] if previous else key
                    self.probe(read(pointer), None if delete else prefix)
                rollback.pop_all()
            return (200 if previous else 201), self.catalog().get(key, {"deleted": key})
