"""Lossless resource archives with bounded extraction into fresh directories."""
import io
import json
from pathlib import Path
import re
import unicodedata
import stat
import sys
import zipfile
import zlib

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contracts.configured_catalog import unique
from contracts.rest import rest_files
from contracts.resource_manifest import RESOURCE_FIELDS, validate_package
from contracts.connections import duckdb_storage


MAX_UPLOAD = 2_500_000
MAX_ASSET = 800_000
IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,127}")


class Problem(Exception):
    def __init__(self, status, message, file=None):
        super().__init__(message)
        self.status = status
        self.details = {"error": message}
        if file:
            self.details["file"] = file


BACKEND_KEYS = {"hasura", "storage", "dataTypes", "eventSource", "triggers", "connectors", "connections", "restConnectors", "restConnections"}


def needs_backend(index):
    return bool(index.get("queries") or BACKEND_KEYS.intersection(index))


def check_paths(names):
    """Reject ambiguous names before reading package bytes or creating any files."""
    files = set()
    directories = set()
    for name in names:
        if not isinstance(name, str) or not name or any(ord(char) < 32 or char in "\\:" for char in name):
            raise Problem(422, "Invalid release path")
        parts = unicodedata.normalize("NFC", name).casefold().split("/")
        if any(part in {"", ".", "..", ".git", ".runtime", ".runtime-data", "rest-connections",
                        "agents.md", ".env"} or part.startswith(".env.") for part in parts):
            raise Problem(422, "Invalid or private release path", name)
        key = "/".join(parts)
        parents = {"/".join(parts[:i]) for i in range(1, len(parts))}
        if key in files or key in directories or parents.intersection(files):
            raise Problem(422, "Conflicting release paths", name)
        files.add(key)
        directories.update(parents)


def release_names(root):
    names = set()
    size = 0
    for path in root.rglob("*"):
        if path.is_symlink():
            raise Problem(422, "Release paths cannot be links")
        if path.is_dir():
            continue
        if path.name in {"AGENTS.md", ".DS_Store"}:
            continue
        if not path.is_file() or path.stat().st_nlink != 1:
            raise Problem(422, "Expected regular resource files")
        names.add(path.relative_to(root).as_posix())
        size += path.stat().st_size
        if len(names) > 256 or size > MAX_UPLOAD:
            raise Problem(413, "Too many or oversized files")
    check_paths(names)
    return names


def release_manifest(data: bytes):
    # Match catalog discovery so duplicate dependency pins cannot shadow each other.
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    except (ValueError, RecursionError) as exc:
        raise Problem(422, "Expected valid UTF-8 JSON with unique keys", "index.json") from exc


def files_for(index, names=(), *, trusted=False):
    try:
        validate_package(index)
    except ValueError as exc:
        raise Problem(422, str(exc), "index.json") from exc
    if not IDENTIFIER.fullmatch(index["id"]):
        raise Problem(422, "Invalid release id", "index.json")
    if set(index) - RESOURCE_FIELDS:
        raise Problem(422, "Unsupported resource field", "index.json")
    if not trusted and (needs_backend(index) or any(name.casefold().startswith("dbt/") for name in names)):
        raise Problem(422, "Backend packages require serve --trusted-backend", "index.json")
    # Manifest references are required files, never a filter for the archive.
    files = {"index.json"}
    try:
        if "ui" in index:
            files.add(index["ui"]["script"])
            if "styles" in index["ui"]:
                files.add(index["ui"]["styles"])
        if "routing" in index:
            files.add(index["routing"]["file"])
        if "hasura" in index:
            files.add(index["hasura"])
        for field, attr in (("queries", "file"), ("dataTypes", "schema"), ("schemas", "file")):
            files.update(item[attr] for item in index.get(field, []))
        files.update(item["file"] for item in index.get("connectors", {}).values() if "file" in item)
        files.update(item["configuredCatalog"] for item in index.get("connections", {}).values())
        if "restConnectors" in index:
            files.update(rest_files(index).values())
        if "storage" in index and (not duckdb_storage(index) or "dataTypes" in index or "restConnections" in index):
            files.add("dbt/dbt_project.yml")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Problem(422, "Invalid resource file declaration", "index.json") from exc
    check_paths(files)
    return files


def pack(directory: Path):
    root = directory.resolve()
    manifest = root / "index.json"
    if manifest.is_symlink() or manifest.stat().st_size > MAX_ASSET:
        raise Problem(422, "Invalid index.json")
    manifest_bytes = manifest.read_bytes()
    index = release_manifest(manifest_bytes)
    names = release_names(root)
    missing = files_for(index, names, trusted=True) - names
    if missing:
        raise Problem(422, "Missing declared resource file", min(missing))
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(names):
            path = root / name
            if path.resolve() != path or not path.is_file() or path.stat().st_size > MAX_ASSET:
                raise Problem(422, "Expected regular file within size limit", name)
            # Retries with the same idempotency key must send identical bytes.
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            data = manifest_bytes if name == "index.json" else path.read_bytes()
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
    if output.tell() > MAX_UPLOAD:
        raise Problem(413, "Release exceeds upload limit")
    return index["id"], output.getvalue()


def unpack(body, target, resource_id, *, trusted=False):
    if len(body) > MAX_UPLOAD:
        raise Problem(413, "Release exceeds upload limit")
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            entries = archive.infolist()
            if len(entries) > 256 or sum(f.file_size for f in entries) > MAX_UPLOAD:
                raise Problem(413, "Too many or oversized files")
            check_paths(entry.filename for entry in entries)
            payload = {}
            for entry in entries:
                name = entry.filename
                if (entry.orig_filename != name or name in payload or entry.flag_bits & 1
                        or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG)
                        or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                    raise Problem(422, "Invalid ZIP entry")
                if entry.file_size > MAX_ASSET:
                    raise Problem(413, "File exceeds size limit")
                payload[name] = archive.read(entry)
            index = release_manifest(payload["index.json"])
            if not files_for(index, payload, trusted=trusted) <= payload.keys() or index["id"] != resource_id:
                raise Problem(422, "Release files or id do not match index.json")
            if target.is_symlink() or (target.exists() and (not target.is_dir() or any(target.iterdir()))):
                raise Problem(409, "Expected an empty package directory")
            for name, data in payload.items():
                path = target / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as file:
                    file.write(data)
            return index
    except (zipfile.BadZipFile, zlib.error, KeyError, ValueError, RecursionError, EOFError) as exc:
        raise Problem(422, "Malformed ZIP, JSON or UTF-8") from exc
