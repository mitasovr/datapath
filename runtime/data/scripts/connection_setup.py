"""Local configuration for a single pending Airbyte request at a time."""
import json
import os
import secrets
import sqlite3
import subprocess
import tempfile
import threading
import time
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if __package__:
    from . import resource_events as events
else:
    import resource_events as events


def write_private(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as out:
        try:
            out.write(value)
            out.flush()
            os.replace(out.name, path)
        finally:
            Path(out.name).unlink(missing_ok=True)


def settings_leaf(path, scope):
    node = json.loads(path.read_bytes(), object_pairs_hook=events.unique_fields) if path.exists() else {}
    for part in scope:
        if not isinstance(node, dict):
            raise ValueError("Invalid connection settings")
        if part not in node:
            return None
        node = node[part]
    return node


class Setup:
    def __init__(self, state, run):
        self.state = state
        self.run = run
        self.lock = threading.Condition()
        self.wake = threading.Event()
        self.stopping = False
        self.submission = threading.Lock()
        self.pending = {}
        self.valid = set()
        self.deadline = None

    def expire(self, now):
        with self.lock:
            if self.deadline is None or now < self.deadline or self.submission.locked():
                return
            token = next(iter(self.pending.values()))[0]["id"]
        try:
            self.answer(token, None)
        except ValueError:
            pass  # The user answered concurrently.

    def current(self):
        with self.lock:
            return next((entry[0] for entry in self.pending.values()), None)

    def next_prompt(self, after):
        with self.lock:
            self.lock.wait_for(lambda: self.stopping or (self.current() or {}).get("id") != after, timeout=20)
            return self.current()

    def paused(self, source, key):
        with self.lock:
            return (source, key) in self.pending

    def waiting(self, queue, source, config, key, name, revision):
        binding = config["connections"][name]
        scope = (config["projectId"], source, name)
        identity = (source, key)
        with self.lock:
            if identity in self.pending:
                return True
            if (scope, revision) in self.valid:
                return False
        current, params, _, executable = events.resolve_source(queue, scope, binding)
        if current != revision:
            return False
        path = self.state / "connections.json"
        previous = settings_leaf(path, scope)
        schema = binding.get("connectionSchema")
        if schema and binding["manifest"] == {"type": "source-sqlite"}:
            # resolve_source has already normalized and validated the SQLite path.
            if params:
                return False
        elif schema and not params and "emptyValid" in binding:
            if binding["emptyValid"]:
                return False
        elif schema and previous is None and "defaultValid" in binding:
            if binding["defaultValid"]:
                return False
        else:
            schema = self.run(binding["manifest"], params, "schema", executable=executable)
        if not schema:
            with self.lock:
                self.valid.add((scope, revision))
            return False
        token = secrets.token_hex(16)
        prompt = dict(id=token, resource=source, name=name, schema=schema, defaults=binding.get("config", {}))
        with self.lock:
            if not self.pending:
                self.deadline = time.monotonic() + 900
            self.pending[identity] = (prompt, previous, (queue, source, config, key, name, revision))
            self.lock.notify_all()
        return True

    def answer(self, token, params):
        with self.submission:
            with self.lock:
                identity, entry = next(iter(self.pending.items()), (None, None))
            if not entry or entry[0]["id"] != token:
                raise ValueError("Expired request")
            _, previous, job = entry
            queue, source, config, key, name, revision = job
            binding = config["connections"][name]
            scope = (config["projectId"], source, name)
            if params is None:
                events.handle_airbyte(*job[:-1], None)
                with closing(sqlite3.connect(queue)) as db:
                    events.complete(db, (source, "airbyte.sync", key))
            else:
                if not isinstance(params, dict):
                    raise ValueError
                manifest = binding["manifest"]
                prepared = params
                executable = None
                if isinstance(manifest, dict):
                    _, executable = events.installed(self.state, manifest)
                    profile = events.contract(manifest)
                    prepared, files = profile.prepare_config(params) if profile else (params, [])
                    if any(f.samefile(queue) or f.samefile(config["database"]) for f in files):
                        raise ValueError
                self.run(manifest, prepared, "check", executable=executable)
                path = self.state / "connections.json"
                if path.is_symlink() or settings_leaf(path, scope) != previous:
                    raise ValueError("Settings changed")
                settings = json.loads(path.read_bytes(), object_pairs_hook=events.unique_fields) if path.exists() else {}
                node = settings
                for part in scope[:-1]:
                    node = node.setdefault(part, {})
                node[name] = {"config": params}
                with closing(sqlite3.connect(queue)) as db, db:
                    db.execute("BEGIN IMMEDIATE")
                    identity_sql = "source_resource=? AND event='airbyte.sync' AND unique_key=? AND completed=0"
                    row = db.execute("SELECT revision FROM events WHERE " + identity_sql, identity).fetchone()
                    if not row or json.loads(row[0]) != [events.binding_scope(config, binding), revision]:
                        raise ValueError("Expired request")
                    write_private(path, json.dumps(settings, allow_nan=False))
                    pinned, _, _, _ = events.resolve_source(queue, scope, binding)
                    db.execute("UPDATE events SET revision=? WHERE " + identity_sql,
                               (json.dumps([events.binding_scope(config, binding), pinned]), *identity))
                with self.lock:
                    self.valid.add((scope, pinned))
            with self.lock:
                del self.pending[identity]
                self.lock.notify_all()
                self.wake.set()
                self.deadline = time.monotonic() + 900 if self.pending else None


@contextmanager
def serve(state, setup):
    env = dict(line.split("=", 1) for line in (state / "runtime.env").read_text().splitlines() if "=" in line)
    port = int(env["DATAPATH_GRAPHQL_PORT"])
    origins = {f"http://{host}:{port}" for host in ("127.0.0.1", "localhost")}

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, *args):
            pass

        def allowed(self):
            return (self.path == "/setup" and self.headers.get("Origin") in origins
                    and self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}")

        def reply(self, status, data=None):
            self.send_response(status)
            self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Methods", "POST")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def do_OPTIONS(self):
            if self.allowed():
                self.reply(200)
            else:
                self.send_error(403)

        def do_POST(self):
            if not self.allowed() or self.headers.get("Content-Type") != "application/json":
                return self.send_error(403)
            try:
                self.connection.settimeout(10)
                length = int(self.headers["Content-Length"])
                if not 0 < length <= 1048576:
                    raise ValueError
                body = json.loads(self.rfile.read(length), object_pairs_hook=events.unique_fields)
                if body == {"wake": True}:
                    setup.wake.set()
                    return self.reply(200)
                if isinstance(body, dict) and set(body) == {"after"}:
                    return self.reply(200, setup.next_prompt(body["after"]))
                if body == {}:
                    return self.reply(200, setup.current())
                setup.answer(body["id"], body["params"])
            except (ValueError, KeyError, TypeError, OSError, sqlite3.Error, subprocess.TimeoutExpired):
                return self.reply(422)
            self.reply(200)

    discovery = state / "compiled/frontend/connection-port.json"
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.daemon_threads = False
        discovery.write_text(str(server.server_port))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield
        finally:
            with setup.lock:
                setup.stopping = True
                setup.lock.notify_all()
            server.shutdown()
            server.server_close()
            discovery.unlink(missing_ok=True)
