"""Closed release format shared by the client and the management API."""
import io
import json
from pathlib import Path
import re
import stat
import sys
import zipfile
import zlib

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from connectors import source_name
from contracts.rest import rest_files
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


DBT_MODEL = re.compile(r"dbt/models/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+[.](?:sql|yml|yaml)")
BACKEND_KEYS = {"hasura", "storage", "dataTypes", "eventSource", "triggers", "connectors", "connections", "restConnectors", "restConnections"}


def needs_backend(index):
    return bool(index.get("queries") or BACKEND_KEYS.intersection(index))


def release_names(root):
    return {p.relative_to(root).as_posix() for p in (root / "dbt").rglob("*") if p.is_file()}


def files_for(index, names=(), *, trusted=False):
    if (not isinstance(index, dict) or type(index.get("version")) is not int
            or index["version"] != 1 or not isinstance(index.get("id"), str)
            or not IDENTIFIER.fullmatch(index["id"])):
        raise Problem(422, "Invalid release id or version", "index.json")
    if set(index) - ({"version", "id", "ui", "queries", "routing"} | BACKEND_KEYS):
        raise Problem(422, "Unsupported resource field", "index.json")
    if needs_backend(index) and not trusted:
        raise Problem(422, "Backend packages require serve --trusted-backend", "index.json")
    if not isinstance(index.get("queries"), list) or not isinstance(index.get("dataTypes", []), list):
        raise Problem(422, "Expected queries and dataTypes arrays", "index.json")
    ui = index.get("ui")
    if not isinstance(ui, dict) or set(ui) not in ({"script"}, {"script", "styles"}):
        raise Problem(422, "Expected script and optional styles", "index.json")
    files = {"index.json"}
    for key, path in ui.items():
        ext = "js" if key == "script" else "css"
        if not isinstance(path, str) or not re.fullmatch(
                r"ui/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-][A-Za-z0-9_.-]*\." + ext, path):
            raise Problem(422, f"Expected ui/*.{ext}", "index.json")
        files.add(path)
    if "routing" in index:
        if index["routing"] != {"file": "routes.json"}:
            raise Problem(422, "Expected routes.json", "index.json")
        files.add("routes.json")
    for field, attr, pattern in (
        ("queries", "file", r"graphql/[A-Za-z0-9_.-]+[.]graphql"),
        ("dataTypes", "schema", r"schemas/[A-Za-z0-9_.-]+[.]json"),
    ):
        for entry in index.get(field, []):
            name = entry.get(attr) if isinstance(entry, dict) else None
            if not isinstance(name, str) or not re.fullmatch(pattern, name):
                raise Problem(422, f"Invalid {field} path", "index.json")
            files.add(name)
    connectors = index.get("connectors", {})
    if not isinstance(connectors, dict):
        raise Problem(422, "Invalid connectors")
    for connector in connectors.values():
        if isinstance(connector, dict) and "type" in connector:
            try:
                source_name(connector)
            except ValueError as exc:
                raise Problem(422, "Invalid packaged source declaration") from exc
            continue
        path = connector.get("file") if isinstance(connector, dict) else None
        if not isinstance(path, str) or not re.fullmatch(r"connectors/[a-z][a-z0-9_]*[.]ya?ml", path):
            raise Problem(422, "Invalid connector path")
        files.add(path)
    connections = index.get("connections", {})
    if not isinstance(connections, dict):
        raise Problem(422, "Invalid connections")
    for connection in connections.values():
        if not isinstance(connection, dict) or not isinstance(connection.get("connector"), str):
            raise Problem(422, "Invalid connection")
        path = connection.get("configuredCatalog")
        if (set(connection) - {"config"} != {"connector", "destination", "configuredCatalog"}
                or not isinstance(connection.get("config", {}), dict)
                or connection["connector"] not in connectors or not isinstance(path, str)
                or not re.fullmatch(r"catalogs/[a-z][a-z0-9_]*[.](json|ya?ml)", path)):
            raise Problem(422, "Invalid configuredCatalog")
        files.add(path)
    if "hasura" in index:
        if index["hasura"] != "hasura/subgraph.json":
            raise Problem(422, "Expected hasura/subgraph.json")
        files.add(index["hasura"])
    try:
        duckdb = duckdb_storage(index)
        if "restConnectors" in index or "restConnections" in index:
            if not duckdb:
                raise ValueError("REST connections require DuckDB")
            files.update(rest_files(index).values())
    except ValueError as exc:
        raise Problem(422, str(exc), "index.json") from exc
    if duckdb and "manifest" in index["storage"]:
        files.add("rest.yaml")
    if not duckdb and "storage" in index:
        storage = index["storage"]
        if (not isinstance(storage, dict) or storage.get("driver") != "sqlite"
                or not isinstance(storage.get("path"), str)
                or not re.fullmatch(r"[a-zA-Z0-9_-]+[.](sqlite|db)", storage["path"])):
            raise Problem(422, "Expected a local SQLite filename")
    if "storage" in index and (not duckdb or "dataTypes" in index or "restConnections" in index):
        files.add("dbt/dbt_project.yml")
        files.update(name for name in names if name == "dbt/packages.yml" or DBT_MODEL.fullmatch(name))
    return files


def pack(directory: Path):
    root = directory.resolve()
    manifest = root / "index.json"
    if manifest.is_symlink() or manifest.stat().st_size > MAX_ASSET:
        raise Problem(422, "Invalid index.json")
    index = json.loads(manifest.read_text())
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files_for(index, release_names(root), trusted=True)):
            path = root / name
            if path.resolve() != path or not path.is_file() or path.stat().st_size > MAX_ASSET:
                raise Problem(422, "Expected regular file within size limit", name)
            # Retries with the same idempotency key must send identical bytes.
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            archive.writestr(entry, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    return index["id"], output.getvalue()


def unpack(body, target, resource_id, *, trusted=False):
    if len(body) > MAX_UPLOAD:
        raise Problem(413, "Release exceeds upload limit")
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            entries = archive.infolist()
            if len(entries) > 256 or sum(f.file_size for f in entries) > MAX_UPLOAD:
                raise Problem(413, "Too many or oversized files")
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
                payload[name].decode("utf-8")
            index = json.loads(payload["index.json"].decode("utf-8"))
            if files_for(index, payload, trusted=trusted) != payload.keys() or index["id"] != resource_id:
                raise Problem(422, "Release files or id do not match index.json")
            for name, data in payload.items():
                path = target / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            return index
    except (zipfile.BadZipFile, zlib.error, KeyError, ValueError, RecursionError, EOFError) as exc:
        raise Problem(422, "Malformed ZIP, JSON or UTF-8") from exc
