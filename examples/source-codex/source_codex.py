"""Airbyte source for the local Codex account's rate limit windows."""
import asyncio
import json
import os
import pwd
import stat
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import time

from airbyte_cdk.entrypoint import AirbyteEntrypoint
from airbyte_cdk.models import (
    AirbyteCatalog, AirbyteConnectionStatus, AirbyteMessage, AirbyteRecordMessage,
    AirbyteStream, ConnectorSpecification, Status, SyncMode, Type,
)
from airbyte_cdk.sources import Source

CODEX = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
SCHEMA = {
    "type": "object",
    "required": ["bucket", "window", "used_percent"],
    "properties": {
        "bucket": {"type": "string"},
        "window": {"type": "string"},
        "used_percent": {"type": "number"},
        "duration_minutes": {"type": "integer"},
        "resets_at": {"type": "integer"},
    },
}


HISTORY_SCHEMA = {
    "type": "object",
    "required": [*SCHEMA["required"], "observed_at", "duration_minutes"],
    "properties": {**SCHEMA["properties"], "observed_at": {"type": "string"}},
}


def observations(line, since, now):
    event = json.loads(line)
    if not isinstance(event, dict) or event.get("type") != "event_msg":
        return
    payload = event.get("payload")
    if not isinstance(payload, dict) or payload.get("type") != "token_count":
        return
    limits = payload.get("rate_limits")
    if not isinstance(limits, dict) or limits.get("limit_id") not in (None, "codex"):
        return
    at = datetime.fromisoformat(event["timestamp"])
    if at.tzinfo is None or not since <= at <= now:
        return
    stamp = at.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    for key in ("primary", "secondary"):
        window = limits.get(key)
        if not isinstance(window, dict) or window.get("window_minutes") != 10080:
            continue
        used = window.get("used_percent")
        if type(used) not in (int, float) or not 0 <= used <= 100:
            continue
        row = dict(observed_at=stamp, bucket="codex", window=key,
                   duration_minutes=10080, used_percent=used)
        reset = window.get("resets_at")
        if type(reset) is int and 0 < reset < 253402300800:
            row["resets_at"] = reset
        yield row


def log_lines(root, since):
    # Bound reads even when rollouts contain huge inline images or partial writes.
    size = 256 * 1024
    if root.is_symlink():
        return
    for folder in ("sessions", "archived_sessions"):
        if not (root / folder).is_dir() or (root / folder).is_symlink():
            continue
        for _, _, files, directory in os.fwalk(root / folder, follow_symlinks=False):
            for name in sorted(files):
                if not name.endswith(".jsonl"):
                    continue
                try:
                    info = os.stat(name, dir_fd=directory, follow_symlinks=False)
                    if not stat.S_ISREG(info.st_mode) or info.st_mtime < since.timestamp():
                        continue
                    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                    with os.fdopen(fd, "rb") as source:
                        if not stat.S_ISREG(os.fstat(fd).st_mode):
                            continue
                        while line := source.readline(size):
                            if not line.endswith(b"\n"):
                                while line and not line.endswith(b"\n"):
                                    line = source.readline(size)
                                continue
                            if b'"token_count"' in line and b'"rate_limits"' in line:
                                yield line
                except OSError:
                    continue


def history(root, now):
    since = now - timedelta(days=15)
    samples = {}
    for line in log_lines(root, since):
        try:
            for row in observations(line, since, now):
                samples[row["observed_at"], row["window"]] = row
        except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
            continue
    # Keep both ends of each plateau so repeated snapshots stay small.
    previous = {}
    kept = {}
    for key in sorted(samples):
        row = samples[key]
        old = previous.get(row["window"])
        if old is None or samples[old]["used_percent"] != row["used_percent"]:
            if old is not None:
                kept[old] = samples[old]
            kept[key] = row
        previous[row["window"]] = key
    for key in previous.values():
        kept[key] = samples[key]
    for key in sorted(kept):
        yield kept[key]


async def exchange(reader, writer):
    async def send(message):
        writer.write(json.dumps(message).encode() + b"\n")
        await writer.drain()

    async def request(number, method, params):
        await send({"id": number, "method": method, "params": params})
        while line := await reader.readline():
            reply = json.loads(line)
            if "method" not in reply and reply.get("id") == number:
                if "result" not in reply:
                    raise ValueError("Codex rejected request")
                return reply["result"]
        raise ValueError("Codex closed connection")

    await request(1, "initialize", {"clientInfo": {"name": "source_codex", "version": "0.2.0"}})
    await send({"method": "initialized"})
    return await request(2, "account/rateLimits/read", {})


async def query():
    # The runner intentionally gives each job a temporary HOME. Use only the
    # OS account's default Codex profile and never accept paths from the job.
    home = pwd.getpwuid(os.getuid()).pw_dir
    proc = await asyncio.create_subprocess_exec(
        CODEX, "app-server", "--listen", "stdio://",
        env={"PATH": os.defpath, "HOME": home, "CODEX_HOME": home + "/.codex"},
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=1024 * 1024,
    )
    try:
        return await asyncio.wait_for(exchange(proc.stdout, proc.stdin), timeout=30)
    finally:
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), timeout=2)
        except TimeoutError:
            if proc.returncode is None:
                proc.kill()
            await proc.communicate()


def windows(result):
    default = result.get("rateLimits") or {}
    buckets = result.get("rateLimitsByLimitId") or {default.get("limitId") or "codex": default}
    rows = []
    for bucket, snapshot in buckets.items():
        for key in ("primary", "secondary"):
            window = snapshot.get(key)
            if window is None:
                continue
            used = window.get("usedPercent")
            if type(used) not in (int, float) or not 0 <= used <= 100:
                raise ValueError("Invalid percentage")
            row = dict(bucket=bucket, window=key, used_percent=used)
            for field, attr in (("duration_minutes", "windowDurationMins"), ("resets_at", "resetsAt")):
                if type(window.get(attr)) is int:
                    row[field] = window[attr]
            rows.append(row)
    if not rows:
        raise ValueError("No limit windows")
    return rows


def fetch_limits():
    try:
        return windows(asyncio.run(query()))
    except Exception:
        raise RuntimeError("Cannot read Codex limits. Check local Codex sign-in.") from None


class SourceCodex(Source):
    def spec(self, logger):
        return ConnectorSpecification(connectionSpecification={
            "type": "object", "properties": {}, "additionalProperties": False,
        }, supportsIncremental=False)

    def discover(self, logger, config):
        if config != {}:
            raise ValueError("No configuration supported")
        return AirbyteCatalog(streams=[AirbyteStream(
            name=name, json_schema=schema, supported_sync_modes=[SyncMode.full_refresh])
            for name, schema in (("limits", SCHEMA), ("usage_history", HISTORY_SCHEMA))])

    def check(self, logger, config):
        try:
            self.discover(logger, config)
            fetch_limits()
        except (ValueError, RuntimeError):
            return AirbyteConnectionStatus(status=Status.FAILED, message="Codex limits unavailable")
        return AirbyteConnectionStatus(status=Status.SUCCEEDED)

    def read(self, logger, config, catalog, state=None):
        self.discover(logger, config)
        names = [entry.stream.name for entry in catalog.streams]
        if (not names or len(set(names)) != len(names) or set(names) - {"limits", "usage_history"}
                or any(e.stream.namespace or e.sync_mode != SyncMode.full_refresh for e in catalog.streams)):
            raise ValueError("Expected distinct full refresh streams")
        for name in names:
            if name == "limits":
                rows = fetch_limits()
            else:
                root = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".codex"
                rows = history(root, datetime.now(timezone.utc))
            stamp = int(time.time() * 1000)
            for row in rows:
                yield AirbyteMessage(type=Type.RECORD, record=AirbyteRecordMessage(
                    stream=name, data=row, emitted_at=stamp))


def main():
    entrypoint = AirbyteEntrypoint(SourceCodex())
    for line in entrypoint.run(entrypoint.parse_args(sys.argv[1:])):
        print(line)
