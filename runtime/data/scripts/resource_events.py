"""Poll resource event views and dispatch each new event once."""
import fcntl
import json
import logging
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


def poll(projects, queue, resources, extractor=None):
    with closing(sqlite3.connect(queue)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS events (
            source_resource TEXT NOT NULL, event TEXT NOT NULL, unique_key TEXT NOT NULL,
            payload TEXT NOT NULL, completed INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (source_resource, event, unique_key)
        )""")
        if "completed" not in {row[1] for row in db.execute("PRAGMA table_info(events)")}:
            db.execute("ALTER TABLE events ADD COLUMN completed INTEGER NOT NULL DEFAULT 1")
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
                if event not in ("file.ready", "pdf.extract") or not isinstance(key, str) or not key:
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
                    handle_pdf(projects, resources, source, key, json.loads(stored), extractor)
                except Exception:
                    LOGGER.exception("Resource %s failed handling pdf.extract (%s)", source, key)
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
    with (state / "resource-events.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        while True:
            try:
                config = json.loads(configuration.read_text())
            except FileNotFoundError:
                return
            if config["generation"] != generation:
                return
            poll(state / "compiled/dbt", state / "resource-events.sqlite",
                 config["resources"], config.get("extractor"))
            time.sleep(2)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    main(Path(sys.argv[1]), sys.argv[2])
