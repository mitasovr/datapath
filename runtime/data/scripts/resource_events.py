"""Poll resource event views and dispatch each new event once."""
import fcntl
import json
import logging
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


def poll(projects, queue, resources):
    with closing(sqlite3.connect(queue)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS events (
            source_resource TEXT NOT NULL, event TEXT NOT NULL, unique_key TEXT NOT NULL,
            payload TEXT NOT NULL, PRIMARY KEY (source_resource, event, unique_key)
        )""")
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
                if event != "file.ready" or not isinstance(key, str) or not key:
                    LOGGER.error("Invalid event identity in %s", source)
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
                        "INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?)",
                        (source, event, key, payload),
                    ).rowcount
                if inserted:
                    dispatch(projects, resources, source, event, key, args)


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
                               "unique_key": key, "payload": payload},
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
            poll(state / "compiled/dbt", state / "resource-events.sqlite", config["resources"])
            time.sleep(2)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    main(Path(sys.argv[1]), sys.argv[2])
