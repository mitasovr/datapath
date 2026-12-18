"""Poll resource event views and dispatch each new event once."""
import fcntl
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
    from .dbt_storage import deploy_resource
else:
    from dbt_storage import deploy_resource


LOGGER = logging.getLogger("datapath.resource_events")


def read_events(database, view):
    identifier = '"' + view.replace('"', '""') + '"'
    with closing(sqlite3.connect(Path(database).as_uri() + "?mode=ro", uri=True)) as source:
        return source.execute(f"SELECT event, unique_key, payload FROM {identifier}").fetchall()


def read_airbyte(manifest, config, state):
    python = os.environ.get("DATAPATH_AIRBYTE_PYTHON") or (
        Path(__file__).resolve().parents[3] / ".datapath-data/airbyte-env/bin/python"
    )
    with tempfile.TemporaryDirectory(prefix="datapath-airbyte-") as work:
        subprocess.run(
            [python, "-I", Path(__file__).resolve().with_name("airbyte_read.py")],
            cwd=work, env={"HOME": work, "PATH": os.defpath, "DO_NOT_TRACK": "1"},
            input=json.dumps({"manifest": manifest.read_text(), "config": config, "state": state}),
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=180, check=True,
        )
        return json.loads((Path(work) / "result.json").read_text())


def handle_airbyte(project, database, key, payload):
    sync = payload.get("sync")
    if not isinstance(sync, str) or not re.fullmatch("[a-z][a-z0-9_]*", sync):
        LOGGER.error("Invalid airbyte.sync identifier")
        return
    with closing(sqlite3.connect(database, timeout=20)) as db:
        if db.execute("SELECT 1 FROM airbyte_runs WHERE request_id=?", (key,)).fetchone():
            return
        previous = db.execute(
            "SELECT state FROM airbyte_runs WHERE sync=? AND status='success' ORDER BY rowid DESC LIMIT 1",
            (sync,),
        ).fetchone()
        try:
            manifest = project / "dbt" / "airbyte" / (sync + ".yaml")
            result = read_airbyte(manifest, payload.get("config", {}), json.loads(previous[0]) if previous else [])
            records = json.dumps(result["records"])
            state = json.dumps(result["state"])
            status = "success"
        except Exception:
            LOGGER.exception("Airbyte read failed for %s/%s", sync, key)
            status, records, state = "failed", None, None
        # The durable receipt and snapshot are the same row. Replay after a
        # crash before queue acknowledgement cannot overwrite a newer snapshot.
        with db:
            db.execute("""
                INSERT INTO airbyte_runs(request_id,sync,status,records,state,finished_at)
                VALUES (?,?,?,?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                ON CONFLICT(request_id) DO NOTHING
            """, (key, sync, status, records, state))


class SyncWorker:
    """One outstanding read per instance, leaving the poller free for PDFs."""
    def __init__(self, executor):
        self.executor = executor
        self.pending = None

    def submit(self, identity, *args):
        if self.pending is None:
            self.pending = (identity, self.executor.submit(handle_airbyte, *args))

    def drain(self, db):
        if self.pending is None or not self.pending[1].done():
            return
        identity, future = self.pending
        self.pending = None
        try:
            future.result()
        except Exception:
            LOGGER.exception("Cannot persist Airbyte run %s", identity)
            return
        with db:
            db.execute("UPDATE events SET completed=1 WHERE source_resource=? AND event=? AND unique_key=?",
                       identity)


def poll(projects, queue, resources, extractor=None, worker=None):
    with closing(sqlite3.connect(queue)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS events (
            source_resource TEXT NOT NULL, event TEXT NOT NULL, unique_key TEXT NOT NULL,
            payload TEXT NOT NULL, completed INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (source_resource, event, unique_key)
        )""")
        if "completed" not in {row[1] for row in db.execute("PRAGMA table_info(events)")}:
            db.execute("ALTER TABLE events ADD COLUMN completed INTEGER NOT NULL DEFAULT 1")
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
                try:
                    args = json.loads(payload)
                    if not isinstance(args, dict):
                        raise ValueError("payload must be a JSON object")
                except (ValueError, TypeError):
                    LOGGER.exception("Invalid event payload for %s/%s", source, key)
                    continue
                identity = (source, event, key)
                with db:
                    inserted = db.execute(
                        "INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?, ?)",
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
                    if event == "airbyte.sync":
                        job = (projects / source, config["database"], key, json.loads(stored))
                        if worker is None:
                            handle_airbyte(*job)
                        else:
                            worker.submit(identity, *job)
                            continue
                    else:
                        handle_pdf(projects, resources, source, key, json.loads(stored), extractor)
                except Exception:
                    LOGGER.exception("Resource %s failed handling %s (%s)", source, event, key)
                    continue
                with db:
                    db.execute("UPDATE events SET completed=1 WHERE source_resource=? AND event=? AND unique_key=?",
                               identity)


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
    with (state / "resource-events.lock").open("a") as lock, ThreadPoolExecutor(max_workers=1) as executor:
        worker = SyncWorker(executor)
        fcntl.flock(lock, fcntl.LOCK_EX)
        while True:
            try:
                config = json.loads(configuration.read_text())
            except FileNotFoundError:
                return
            if config["generation"] != generation:
                return
            poll(state / "compiled/dbt", state / "resource-events.sqlite",
                 config["resources"], config.get("extractor"), worker)
            time.sleep(2)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    main(Path(sys.argv[1]), sys.argv[2])
