"""Loopback-only resource management. One serialized writer per instance."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
from socketserver import TCPServer
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import threading
import uuid

from management_store import Store, read
from urllib.parse import urlsplit
from resource_package import MAX_UPLOAD, Problem


@contextmanager
def instance_lock(state: Path):
    fd = os.open(state, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Instance already managed") from exc
        yield
    finally:
        os.close(fd)


def write_json_atomic(path: Path, value: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


class Server(ThreadingHTTPServer):
    def server_bind(self):
        # The listener is loopback-only. Avoid reverse DNS on every startup.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address

    def __init__(self, state, token, port, url):
        if not token.isascii() or len(token.strip()) < 32:
            raise RuntimeError("Set DATAPATH_MANAGEMENT_TOKEN to a random secret (at least 32 ASCII characters)")
        self.token = token
        self.store = Store(state, url)
        self.base = urlsplit(url).path.rstrip("/")
        self.lock = threading.Lock()
        self.pending = threading.BoundedSemaphore(8)
        self.writer = ThreadPoolExecutor(max_workers=1)
        self.jobs = state / "management-operations"
        self.jobs.mkdir(mode=0o700, exist_ok=True)
        for path in self.jobs.glob("*.json"):
            old = read(path)
            if old["status"] == "queued":
                write_json_atomic(path, {**old, "status": "failed", "httpStatus": 500,
                                         "error": "Interrupted. Check active revision before retrying."})
        super().__init__(("127.0.0.1", port), Handler)

    def server_close(self):
        super().server_close()
        self.writer.shutdown()

    def apply(self, path, job, args):
        try:
            with self.lock:
                try:
                    code, data = self.store.apply(*args, False)
                except Problem as exc:
                    code, data = exc.status, exc.details
                except Exception:
                    import traceback
                    traceback.print_exc()
                    code, data = 500, {"error": "Publication failed. Check local service logs."}
                write_json_atomic(path, {**job, **data, "httpStatus": code,
                                         "status": "succeeded" if code < 400 else "failed"})
        finally:
            self.pending.release()

    def submit(self, args, identity):
        key, body, match, create, delete = args
        metadata = json.dumps([key, match, create, delete]).encode()
        digest = hashlib.sha256(metadata)
        digest.update(body)
        fingerprint = digest.hexdigest()
        if identity and len(identity) > 128:
            raise Problem(400, "Invalid Idempotency-Key")
        op = hashlib.sha256((identity or uuid.uuid4().hex).encode()).hexdigest()
        path = self.jobs / (op + ".json")
        with self.lock:
            if path.exists():
                job = read(path)
                if job["fingerprint"] != fingerprint:
                    raise Problem(409, "Idempotency key already used with another request")
            else:
                self.store.check(args[0], *args[2:])
                if not self.pending.acquire(blocking=False):
                    raise Problem(503, "Publication queue full")
                job = {"operation": op, "status": "queued", "fingerprint": fingerprint}
                try:
                    write_json_atomic(path, job)
                    self.writer.submit(self.apply, path, job, args)
                except Exception:
                    self.pending.release()
                    raise
        return 202, job, {"Location": self.base + "/api/operations/" + op}


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def dispatch(self):
        auth = self.headers.get("Authorization", "")
        if not auth.isascii() or not hmac.compare_digest(auth, "Bearer " + self.server.token):
            raise Problem(401, "Unauthorized")
        store = self.server.store
        if not self.path.startswith(self.server.base + "/"):
            raise Problem(404, "Unknown endpoint")
        self.path = self.path[len(self.server.base):]
        op = re.fullmatch(r"/api/operations/([0-9a-f]{64})", self.path)
        if op and self.command == "GET":
            path = self.server.jobs / (op[1] + ".json")
            if path.is_file():
                return 200, read(path), {}
        if self.path == "/api/resources" and self.command == "GET":
            with self.server.lock:
                return 200, {"resources": list(store.catalog().values())}, {}
        route = re.fullmatch(r"/api/resources/([a-z][a-z0-9_]{0,127})(/validate|/data)?", self.path)
        if not route:
            raise Problem(404, "Unknown endpoint")
        key = route[1]
        if (route[2] == "/data") != (self.command == "DELETE"):
            raise Problem(405, "Unsupported method")
        validate = route[2] == "/validate"
        if self.command == "GET" and not validate:
            with self.server.lock:
                info = store.catalog().get(key)
            if not info:
                raise Problem(404, "Unknown resource")
            return 200, info, {"ETag": '"' + info["revision"] + '"'}
        if validate != (self.command == "POST"):
            raise Problem(405, "Unsupported method")
        delete = self.command == "DELETE"
        body = b""
        if not delete:
            if self.headers.get_content_type() != "application/zip":
                raise Problem(415, "Expected application/zip")
            size = self.headers.get("Content-Length", "")
            if not re.fullmatch("[0-9]{1,10}", size):
                raise Problem(411, "Content-Length required")
            if int(size) > MAX_UPLOAD:
                raise Problem(413, "Release exceeds upload limit")
            body = self.rfile.read(int(size))
            if len(body) != int(size):
                raise Problem(400, "Incomplete body")
        args = (key, body, self.headers.get("If-Match"), self.headers.get("If-None-Match"), delete)
        if validate:
            with self.server.lock:
                code, data = store.apply(*args, True)
            return code, data, {}
        return self.server.submit(args, self.headers.get("Idempotency-Key"))

    def handle_api(self):
        try:
            code, data, headers = self.dispatch()
        except Problem as exc:
            code, data, headers = exc.status, exc.details, {}
        except Exception:
            import traceback
            traceback.print_exc()
            code, data, headers = 500, {"error": "Check management service logs"}, {}
        raw = json.dumps(data).encode()
        self.send_response(code)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_PUT = do_POST = do_DELETE = handle_api


def make_server(state, token, port, url):
    return Server(state, token, port, url)
