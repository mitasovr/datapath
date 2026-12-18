#!/usr/bin/env python3
"""Read-only Airbyte Python CDK source. One snapshot spans every selected table."""
import json
import sqlite3
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path

from airbyte_cdk.entrypoint import AirbyteEntrypoint
from airbyte_cdk.models import (
    AirbyteCatalog, AirbyteConnectionStatus, AirbyteMessage, AirbyteRecordMessage,
    AirbyteStateBlob, AirbyteStateMessage, AirbyteStateType, AirbyteStream,
    AirbyteStreamState, ConnectorSpecification, Status, StreamDescriptor, SyncMode, Type,
)
from airbyte_cdk.sources import Source

if __package__:
    from .contract import IDENTIFIER, validate_entry
else:
    from contract import IDENTIFIER, validate_entry


@contextmanager
def open_source(path):
    if not path.is_file() or path.resolve(strict=True) != path:
        raise ValueError("Expected a regular SQLite file at its canonical path")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8_000_000)
        deadline = time.monotonic() + 30
        db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 10000)
        db.execute("BEGIN")
        yield db


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def scalar(value, kinds):
    if value is None and "null" in kinds:
        return None
    if isinstance(value, str) and "string" in kinds:
        return value
    if isinstance(value, int):
        if "integer" in kinds or "number" in kinds:
            return value
        if "boolean" in kinds and value in (0, 1):
            return bool(value)
    if isinstance(value, float) and "number" in kinds:
        return value
    raise ValueError("SQLite value does not match the catalog type")


def rows(db, table, columns):
    available = {row[1] for row in db.execute(f"PRAGMA main.table_xinfo({quote(table)})") if row[6] == 0}
    if not set(columns) <= available:
        raise ValueError("Expected explicit stored SQLite columns")
    projection = ", ".join(map(quote, columns))
    kinds = [col["type"] if isinstance(col["type"], list) else [col["type"]] for col in columns.values()]
    for row in db.execute(f"SELECT {projection} FROM main.{quote(table)}"):
        yield {key: scalar(value, allowed) for key, value, allowed in zip(columns, row, kinds)}


def available(db):
    """Discover ordinary tables and stored columns compatible with this source."""
    streams = []
    for _, name, kind, *_ in db.execute("PRAGMA main.table_list"):
        if kind != "table" or not IDENTIFIER.fullmatch(name) or name.startswith("sqlite_"):
            continue
        stored = {r[1]: r[2].upper() for r in db.execute(f"PRAGMA main.table_xinfo({quote(name)})")
                  if r[6] == 0 and IDENTIFIER.fullmatch(r[1])}
        if not stored:
            continue
        properties = {}
        for column, declared in stored.items():
            if "INT" in declared:
                kinds = ["integer", "boolean"]
            elif any(part in declared for part in ("CHAR", "CLOB", "TEXT")):
                kinds = ["string"]
            elif any(part in declared for part in ("REAL", "FLOA", "DOUB")):
                kinds = ["number"]
            else:
                kinds = ["number", "string", "boolean"]
            properties[column] = {"type": [*kinds, "null"]}
        streams.append(AirbyteStream(
            name=name,
            json_schema={"type":"object", "properties":properties},
            supported_sync_modes=[SyncMode.full_refresh],
        ))
    return AirbyteCatalog(streams=streams)


class SourceSQLite(Source):
    def spec(self, logger):
        return ConnectorSpecification(connectionSpecification={
            "type": "object", "additionalProperties": False, "required": ["path"],
            "properties": {
                "path": {"type": "string", "minLength": 1, "airbyte_secret": True},
            },
        }, supportsIncremental=False)

    def check(self, logger, config):
        try:
            self.discover(logger, config)
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
            return AirbyteConnectionStatus(status=Status.FAILED, message="Cannot read SQLite database")
        return AirbyteConnectionStatus(status=Status.SUCCEEDED)

    def discover(self, logger, config):
        with open_source(Path(config["path"])) as db:
            return available(db)

    def read(self, logger, config, catalog, state=None):
        # Full refresh ignores previous cursors. Validate again inside the snapshot.
        with open_source(Path(config["path"])) as db:
            tables = {r[1] for r in db.execute("PRAGMA main.table_list") if r[2] == "table"}
            selected = []
            for entry in catalog.streams:
                stream = entry.stream
                name = validate_entry({
                    "stream": {"name": stream.name, "namespace": stream.namespace,
                               "json_schema": stream.json_schema,
                               "supported_sync_modes": [m.value for m in stream.supported_sync_modes]},
                    "sync_mode": entry.sync_mode.value,
                    "destination_sync_mode": entry.destination_sync_mode.value,
                })
                if name not in tables:
                    raise ValueError("Missing or repeated SQLite table")
                tables.remove(name)
                selected.append(stream)
            if not selected:
                raise ValueError("Empty catalog")
            count = size = 0
            for stream in selected:
                for record in rows(db, stream.name, stream.json_schema["properties"]):
                    count += 1
                    output = record if len(selected) == 1 else {
                        "stream": stream.name, "namespace": stream.namespace, "data": record}
                    size += len(json.dumps(output, allow_nan=False)) + 2
                    if count > 100_000 or size > 16_000_000:
                        raise ValueError("SQLite snapshot exceeds the in-memory limit")
                    yield AirbyteMessage(type=Type.RECORD, record=AirbyteRecordMessage(
                        stream=stream.name, namespace=stream.namespace, data=record,
                        emitted_at=time.time_ns() // 1_000_000))
            for stream in selected:
                yield AirbyteMessage(type=Type.STATE, state=AirbyteStateMessage(
                    type=AirbyteStateType.STREAM, stream=AirbyteStreamState(
                        stream_descriptor=StreamDescriptor(name=stream.name, namespace=stream.namespace),
                        stream_state=AirbyteStateBlob(__ab_no_cursor_state_message=True))))


def main():
    source = SourceSQLite()
    entrypoint = AirbyteEntrypoint(source)
    args = entrypoint.parse_args(sys.argv[1:])
    columns = {}
    if args.command == "read":
        catalog = source.read_catalog(args.catalog)
        columns = {s.stream.name: s.stream.json_schema["properties"] for s in catalog.streams}
    for line in entrypoint.run(args):
        # CDK 7.52 drops None even inside RECORD.data. A projected SQL row
        # always has every selected column, including explicit SQL NULLs.
        if columns:
            message = json.loads(line)
            if message["type"] == "RECORD":
                record = message["record"]
                for key in columns[record["stream"]]:
                    record["data"].setdefault(key, None)
                line = json.dumps(message, allow_nan=False)
        print(line)


if __name__ == "__main__":
    main()
