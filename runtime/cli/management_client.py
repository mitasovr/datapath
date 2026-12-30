"""Command line client for the authenticated loopback listener."""
import http.client
import json
import os
from pathlib import Path
import time

from resource_package import pack, Problem


def register(commands):
    group = commands.add_parser("manage", help="Replace the current application or delete inactive data over local HTTP")
    group.add_argument("--port", type=int, default=os.getenv("DATAPATH_MANAGEMENT_PORT", "3282"))
    group.add_argument("--base-path", default="/")
    actions = group.add_subparsers(dest="action", required=True)
    serve = actions.add_parser("serve")
    serve.add_argument("--instance", default="local")
    serve.add_argument("--trusted-backend", action="store_true",
                       help="Allow trusted local dbt packages and same-instance restarts")
    actions.add_parser("list")
    for action in ("info", "delete-data", "validate", "deploy", "operation"):
        parser = actions.add_parser(action)
        if action in ("validate", "deploy"):
            parser.add_argument("directory", type=Path)
        else:
            parser.add_argument("id")
        if action in ("deploy", "delete-data"):
            parser.add_argument("--if-match", required=True, help="Current root revision")
            parser.add_argument("--idempotency-key")
            parser.add_argument("--no-wait", action="store_true")


def gateway_probe(port, base, pointer):
    for path in ["/runtime/revision.json", "/"]:
        connection = http.client.HTTPConnection("127.0.0.1", int(port), timeout=5)
        try:
            connection.request("GET", base + path)
            response = connection.getresponse()
            if response.status != 200:
                raise RuntimeError(f"Gateway refused {path}")
            if path == "/runtime/revision.json" and json.loads(response.read(8192)) != pointer:
                raise RuntimeError("Gateway is serving a different revision")
        finally:
            connection.close()


def run(args, instance_state, configured_port):
    token = os.environ.get("DATAPATH_MANAGEMENT_TOKEN")
    if not token:
        raise RuntimeError("Set DATAPATH_MANAGEMENT_TOKEN")
    if args.action == "serve":
        from functools import partial
        from management import make_server, instance_lock
        from management_store import read
        from manage import runtime_endpoint
        from urllib.parse import urlsplit
        state = instance_state(args.instance)
        port = configured_port(state)
        url = runtime_endpoint(state / "runtime.env")
        base = urlsplit(url).path
        with instance_lock(state):
            gateway_probe(port, base, read(state / "compiled/frontend/revision.json"))
            with make_server(state, token, args.port, url) as server:
                server.store.instance = args.instance
                os.environ.pop("DATAPATH_MANAGEMENT_TOKEN", None)
                server.store.trusted_backend = args.trusted_backend
                server.store.probe = partial(gateway_probe, port, base)
                print(f"Management listening on http://127.0.0.1:{server.server_port}{base}", flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
        return

    def request(method, path, body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", args.port, timeout=60)
        try:
            conn.request(method, args.base_path.rstrip("/") + path, body, {"Authorization": "Bearer " + token, **headers})
            response = conn.getresponse()
            result = json.loads(response.read())
            if response.status >= 400 or result.get("status") == "failed":
                raise RuntimeError(f"HTTP {result.get('httpStatus', response.status)} {json.dumps(result)}")
            return result
        finally:
            conn.close()

    path = "/api/resources"
    if args.action in ("list", "info"):
        data = request("GET", path if args.action == "list" else path + "/" + args.id)
    elif args.action == "operation":
        data = request("GET", "/api/operations/" + args.id)
    else:
        body = None
        headers = {}
        if args.action == "delete-data":
            key = args.id
        else:
            try:
                key, body = pack(args.directory)
            except Problem as exc:
                raise RuntimeError(json.dumps(exc.details)) from exc
            headers["Content-Type"] = "application/zip"
        path += "/" + key
        if args.action == "validate":
            data = request("POST", path + "/validate", body, **headers)
        else:
            headers["If-Match"] = '"' + args.if_match.strip('"') + '"'
            if args.action == "delete-data":
                path += "/data"
            if args.idempotency_key:
                headers["Idempotency-Key"] = args.idempotency_key
            data = request("DELETE" if args.action == "delete-data" else "PUT", path, body, **headers)
            deadline = time.monotonic() + 600
            while not args.no_wait and data["status"] == "queued":
                if time.monotonic() > deadline:
                    raise RuntimeError("Still queued. Check manage operation " + data["operation"])
                time.sleep(.1)
                data = request("GET", "/api/operations/" + data["operation"])
    print(json.dumps(data, indent=2))
