"""Poll resource event views and dispatch each new event once."""
import fcntl
import hashlib
import json
import logging
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

if __package__:
    from runtime.connectors import installed
    from .dbt_storage import deploy_resource
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from connectors import installed
    from dbt_storage import deploy_resource


LOGGER = logging.getLogger("datapath.resource_events")


def read_events(database, view):
    identifier = '"' + view.replace('"', '""') + '"'
    with closing(sqlite3.connect(Path(database).as_uri() + "?mode=ro", uri=True)) as source:
        return source.execute(f"SELECT event, unique_key, payload FROM {identifier}").fetchall()


def prepare_config(config, capabilities):
    files = []
    config = dict(config)
    for field in capabilities.get("fileInputs", []):
        if field not in config:
            continue
        raw = config[field]
        if not isinstance(raw, str):
            raise ValueError("Expected a file path")
        path = Path(raw).expanduser() if raw.startswith("~/") else Path(raw)
        if not path.is_absolute():
            raise ValueError("Expected an absolute input path")
        if "rest-connections" in path.resolve().parts:
            raise ValueError("Private REST connection file")
        config[field] = str(path)
        files.append(path)
    return config, files


def resolve_source(queue, scope, binding):
    """Pin effective settings. An instance entry replaces the entire resource default."""
    manifest = binding["manifest"]
    revision = binding["revision"]
    try:
        try:
            text = Path(queue).with_name("connections.json").read_text(encoding="utf-8")
        except FileNotFoundError:
            text = "{}"
        node = json.loads(text, object_pairs_hook=unique_fields)
        for key in scope:
            if not isinstance(node, dict):
                raise ValueError("Invalid connection settings")
            if key not in node:
                node = {"config": binding.get("config", {})}
                break
            node = node[key]
        if not isinstance(node, dict) or set(node) != {"config"} or not isinstance(node["config"], dict):
            raise ValueError("Expected one config object per connection")
        config = node["config"]
        files = []
        executable = None
        capabilities = {}
        if isinstance(manifest, dict):
            try:
                item, executable = installed(Path(queue).parent, manifest)
            except (OSError, ValueError):
                LOGGER.error("Cannot resolve %s for %s. Check datapath connectors list and install the trusted package.",
                             manifest.get("type"), scope)
                return None, {}, files, None, {}
            capabilities = item.get("capabilities", {})
            config, files = prepare_config(config, capabilities)
            revision = hashlib.sha256(json.dumps([revision, item], sort_keys=True).encode()).hexdigest()
        if config:
            revision = hashlib.sha256(json.dumps(
                [revision, config], sort_keys=True, allow_nan=False).encode()).hexdigest()
        return revision, config, files, executable, capabilities
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        return None, {}, [], None, {}


def read_airbyte(manifest, catalog, config, state, *, executable=None, capabilities=None):
    return connector_job(manifest, config, "read", executable=executable, configuredCatalog=catalog, state=state, capabilities=capabilities)


def connector_job(manifest, config, action, *, executable=None, **options):
    python = os.environ.get("DATAPATH_AIRBYTE_PYTHON") or (
        Path(__file__).resolve().parents[3] / ".datapath-data/airbyte-env/bin/python"
    )
    with tempfile.TemporaryDirectory(prefix="datapath-airbyte-") as work:
        process = subprocess.run(
            [python, "-I", Path(__file__).resolve().with_name("airbyte_read.py")],
            cwd=work, env={"HOME": work, "TMPDIR": work, "PATH": os.defpath,
                           "DO_NOT_TRACK": "1", "AIRBYTE_OFFLINE_MODE": "1"},
            input=json.dumps({"manifest": manifest, "config": config, "action": action, "executable": str(executable) if executable else None, **options}),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True, timeout=180,
        )
        if process.returncode:
            raise ValueError("Airbyte operation failed")
        return json.loads((Path(work) / "result.json").read_text())


def unique_fields(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("Duplicate event field")
    return values


def resolve_connection(config, payload):
    if not isinstance(payload, dict) or set(payload) != {"connection"} or not isinstance(payload["connection"], str):
        raise ValueError("Expected only a connection name")
    name = payload["connection"]
    binding = config.get("connections", {}).get(name)
    if not binding:
        raise ValueError("Unknown connection")
    return name, binding


def binding_scope(config, binding):
    return [config["projectId"], str(Path(config["database"]).resolve()), binding["destination"]]


def handle_airbyte(queue, source, config, key, name, revision):
    binding = config["connections"][name]
    dest = binding["destination"]
    if not re.fullmatch("[a-z][a-z0-9_]*", dest):
        raise ValueError("Invalid destination")
    table = f'main."{dest}"'
    scope = (config["projectId"], source, name)
    current, params, files, executable, capabilities = resolve_source(queue, scope, binding)
    if any(path.is_file() and (path.samefile(queue) or path.samefile(config["database"]))
           for path in files):
        LOGGER.error("Rejected source overlapping a runtime write target for %s", scope)
        return
    checkpoint_revision = json.dumps([binding_scope(config, binding), revision])
    # Use one rollback-journal transaction across the private and resource files.
    # No write lock is held during the network read.
    with closing(sqlite3.connect(config["database"], timeout=20)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("ATTACH DATABASE ? AS private", (str(queue),))
        for schema in ("main", "private"):
            if db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] not in ("delete", "truncate", "persist"):
                raise ValueError("Airbyte requires rollback journals for atomic cross-file writes")
        if db.execute(f"SELECT 1 FROM {table} WHERE request_id=?", (key,)).fetchone():
            return
        checkpoint = db.execute("""
            SELECT revision, request_id, state FROM private.airbyte_checkpoints
            WHERE project=? AND resource=? AND connection=?
        """, scope).fetchone()
        state = []
        if checkpoint and checkpoint[0] == checkpoint_revision and db.execute(
            f"SELECT 1 FROM {table} WHERE request_id=? AND sync=? AND status='success'",
            (checkpoint[1], name),
        ).fetchone():
            state = json.loads(checkpoint[2])
        try:
            if not revision or revision != current:
                raise ValueError("Queued connection has changed")
            options = {"executable": executable}
            if capabilities:
                options["capabilities"] = capabilities
            result = read_airbyte(binding["manifest"], binding["configuredCatalog"], params, state, **options)
            records = json.dumps(result["records"], allow_nan=False)
            next_state = json.dumps(result["state"], allow_nan=False)
            status = "success"
        except Exception:
            LOGGER.exception("Airbyte read failed for %s/%s", name, key)
            status, records = "failed", None
        with db:
            db.execute(f"""
                INSERT INTO {table}(request_id,sync,status,records,finished_at)
                VALUES (?,?,?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            """, (key, name, status, records))
            if status == "success":
                db.execute("""
                    INSERT OR REPLACE INTO private.airbyte_checkpoints
                    (project,resource,connection,revision,request_id,state) VALUES (?,?,?,?,?,?)
                """, (*scope, checkpoint_revision, key, next_state))


class SyncWorker:
    """Reserve one slot per resource connection, even across repeated polls."""
    def __init__(self, executor, capacity=4, setup=None):
        self.setup = setup
        self.executor = executor
        self.capacity = capacity
        self.pending = {}
        self.retry_after = {}

    def run(self, *job):
        if self.setup and job[-1] is not False:
            try:
                if self.setup.waiting(*job):
                    return True
            except Exception:
                LOGGER.error("Cannot inspect connection configuration")
                return handle_airbyte(*job[:-1], None)
        return handle_airbyte(*job)

    def submit(self, identity, queue, source, config, key, name, revision):
        slot = (source, name)
        if self.setup and self.setup.paused(source, key):
            return
        if time.monotonic() < self.retry_after.get(slot, 0):
            return
        if slot not in self.pending and len(self.pending) < self.capacity:
            future = self.executor.submit(self.run, queue, source, config, key, name, revision)
            self.pending[slot] = (identity, future)

    def drain(self, db):
        for slot, (identity, future) in list(self.pending.items()):
            if not future.done():
                continue
            del self.pending[slot]
            try:
                if future.result() is True:
                    continue
            except Exception:
                self.retry_after[slot] = time.monotonic() + 30
                LOGGER.exception("Cannot persist Airbyte run %s", identity)
                continue
            self.retry_after.pop(slot, None)
            complete(db, identity)


def complete(db, identity):
    with db:
        db.execute("UPDATE events SET completed=1 WHERE source_resource=? AND event=? AND unique_key=?", identity)


def enqueue_sync(db, queue, identity, config, payload):
    existing = db.execute("""
        SELECT completed, revision FROM events WHERE source_resource=? AND event=? AND unique_key=?
    """, identity).fetchone()
    if existing and (existing[0] or existing[1] is not None):
        return
    try:
        args = json.loads(payload, object_pairs_hook=unique_fields)
        name, binding = resolve_connection(config, args)
        payload = json.dumps({"connection": name})
        # A legacy pending request has no pinned revision. Fail it without
        # making a network request if the new view still publishes its key.
        pinned, _, _, _, _ = resolve_source(queue, (config["projectId"], identity[0], name), binding)
        revision = json.dumps([binding_scope(config, binding), False if existing else pinned])
    except (ValueError, TypeError):
        # Reject untrusted payloads without persisting their contents.
        LOGGER.exception("Rejected Airbyte job %s", identity)
        payload, revision = "{}", None
    with db:
        db.execute("""
            INSERT OR REPLACE INTO events(source_resource,event,unique_key,payload,completed,revision)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (*identity, payload, int(revision is None), revision))


def dispatch_syncs(db, queue, resources, worker):
    # Process durable jobs even when the publishing view no longer lists them.
    jobs = db.execute("""
        SELECT source_resource, event, unique_key, payload, revision FROM events
        WHERE event='airbyte.sync' AND completed=0 ORDER BY rowid
    """).fetchall()
    blocked = set()
    for source, event, key, payload, revision in jobs:
        identity = (source, event, key)
        config = resources.get(source)
        if not config:
            continue
        try:
            name, binding = resolve_connection(config, json.loads(payload))
            scope, revision = json.loads(revision)
            if scope != binding_scope(config, binding):
                raise ValueError("Queued Airbyte destination has changed")
        except (ValueError, TypeError):
            LOGGER.exception("Rejected Airbyte job %s", identity)
            complete(db, identity)
            continue
        if (source, name) in blocked:
            continue
        job = (queue, source, config, key, name, revision)
        if worker is not None:
            blocked.add((source, name))
            worker.submit(identity, *job)
            continue
        try:
            handle_airbyte(*job)
        except Exception:
            LOGGER.exception("Cannot persist Airbyte run %s", identity)
            blocked.add((source, name))
            continue
        complete(db, identity)


def poll(projects, queue, resources, extractor=None, worker=None):
    with closing(sqlite3.connect(queue)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS events (
            source_resource TEXT NOT NULL, event TEXT NOT NULL, unique_key TEXT NOT NULL,
            payload TEXT NOT NULL, completed INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (source_resource, event, unique_key)
        )""")
        if "completed" not in {row[1] for row in db.execute("PRAGMA table_info(events)")}:
            db.execute("ALTER TABLE events ADD COLUMN completed INTEGER NOT NULL DEFAULT 1")
        if "revision" not in {row[1] for row in db.execute("PRAGMA table_info(events)")}:
            db.execute("ALTER TABLE events ADD COLUMN revision TEXT")
        db.execute("""CREATE TABLE IF NOT EXISTS airbyte_checkpoints (
            project TEXT NOT NULL, resource TEXT NOT NULL, connection TEXT NOT NULL,
            revision TEXT NOT NULL, request_id TEXT NOT NULL, state TEXT NOT NULL,
            PRIMARY KEY(project, resource, connection)
        )""")
        if worker is not None:
            worker.drain(db)
        for source, config in resources.items():
            view = config.get("eventSource")
            if not view:
                continue
            try:
                events = read_events(config["database"], view)
            except sqlite3.Error:
                LOGGER.exception("Cannot read event view for %s", source)
                continue
            for event, key, payload in events:
                if event not in ("file.ready", "pdf.extract", "airbyte.sync") or not isinstance(key, str) or not key:
                    LOGGER.error("Invalid event identity in %s", source)
                    continue
                identity = (source, event, key)
                if event == "airbyte.sync":
                    enqueue_sync(db, queue, identity, config, payload)
                    continue
                try:
                    args = json.loads(payload)
                    if not isinstance(args, dict):
                        raise ValueError("payload must be a JSON object")
                except (ValueError, TypeError):
                    LOGGER.exception("Invalid event payload for %s/%s", source, key)
                    continue
                with db:
                    inserted = db.execute(
                        "INSERT OR IGNORE INTO events(source_resource,event,unique_key,payload,completed) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (*identity, payload, int(event == "file.ready")),
                    ).rowcount
                if event == "file.ready":
                    if inserted:
                        dispatch(projects, resources, source, event, key, args)
                    continue
                stored, completed = db.execute(
                    "SELECT payload, completed FROM events WHERE source_resource=? AND event=? AND unique_key=?",
                    identity,
                ).fetchone()
                if completed:
                    continue
                try:
                    handle_pdf(projects, resources, source, key, json.loads(stored), extractor)
                except Exception:
                    LOGGER.exception("Resource %s failed handling %s (%s)", source, event, key)
                    continue
                complete(db, identity)
        dispatch_syncs(db, queue, resources, worker)


def extract_pdf_blocks(extractor, payload):
    if not extractor:
        raise RuntimeError("The PDF extraction executable is not configured")
    result = subprocess.run(
        [*extractor, "extract-blocks"], input=json.dumps(payload),
        capture_output=True, text=True, timeout=120,
    )
    if result.returncode:
        raise RuntimeError(f"PDF extraction failed: {result.stderr.strip()[:1000]}")
    return json.loads(result.stdout)


def handle_pdf(projects, resources, source, key, payload, extractor):
    selector = payload["select"]
    if not isinstance(selector, str) or not selector.strip():
        raise ValueError("pdf.extract requires a dbt selector")
    blocks = extract_pdf_blocks(extractor, {"layout": payload["layout"], "formats": payload["formats"]})
    config = resources[source]
    deploy_resource(
        projects / source, Path(config["database"]),
        attachments={name: Path(resources[name]["database"]) for name in config["attachments"]},
        selector=selector,
        variables={"event": "pdf.extract", "source_resource": source, "unique_key": key,
                   "extraction_result": blocks},
    )


def pdf_formats(project):
    models = project / "dbt" / "models"
    formats = {}

    def add_format(path, statement, block):
        statement_key = statement.relative_to(models).as_posix()
        blocks = formats.setdefault(statement_key, {})
        if block in blocks:
            raise ValueError(f"Multiple PDF formats for {statement_key}/{block}")
        schema = path.with_suffix(".json")
        if path.name.endswith(".pdf-extract.yaml"):
            schema = path.with_name(path.name.removesuffix(".pdf-extract.yaml") + ".schema.json")
        blocks[block] = {
            "dsl": path.read_text(),
            "schema": json.loads(schema.read_text()),
        }

    for path in sorted(models.glob("**/pdf_extract/*.yaml")):
        add_format(path, path.parent.parent, path.stem.removesuffix(".pdf-extract"))
    for path in sorted(models.glob("**/statements/*/blocks/*/*.yaml")):
        block = path.parent
        add_format(path, block.parent.parent, block.name)
    return formats


def dispatch(projects, resources, source, event, key, payload):
    for target, config in resources.items():
        for trigger in config["triggers"]:
            if trigger["event"] != event:
                continue
            attachments = {name: Path(resources[name]["database"])
                           for name in config["attachments"]}
            try:
                deploy_resource(
                    projects / target, Path(config["database"]), attachments=attachments,
                    selector=trigger["attributes"]["select"],
                    variables={"event": event, "source_resource": source,
                               "unique_key": key, "payload": payload,
                               "pdf_formats": pdf_formats(projects / target)},
                )
            except Exception:
                LOGGER.exception("Resource %s failed handling %s from %s (%s)",
                                 target, event, source, key)


def main(state, generation):
    configuration = state / "resource-events.json"
    with (state / "resource-events.lock").open("a") as lock, ThreadPoolExecutor(max_workers=4) as executor:
        from connection_setup import Setup, serve
        setup = Setup(Path(json.loads(configuration.read_text())["private"]), connector_job)
        worker = SyncWorker(executor, setup=setup)
        fcntl.flock(lock, fcntl.LOCK_EX)
        with serve(state, setup):
            run_loop(state, generation, configuration, worker)


def run_loop(state, generation, configuration, worker):
    while True:
        try:
            config = json.loads(configuration.read_text())
        except FileNotFoundError:
            return
        if config["generation"] != generation:
            return
        worker.setup.wake.clear()
        worker.setup.expire(time.monotonic())
        poll(state / "compiled/dbt", Path(config.get("private", state)) / "resource-events.sqlite",
             config["resources"], config.get("extractor"), worker)
        worker.setup.wake.wait(timeout=2)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    main(Path(sys.argv[1]), sys.argv[2])
