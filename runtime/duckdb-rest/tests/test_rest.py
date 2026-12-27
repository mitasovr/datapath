"""End-to-end tests against a real DuckDB CLI and a deterministic HTTP source."""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "target/rest.duckdb_extension"
MANIFEST = """
base_url: http://127.0.0.1:PORT/api
tables:
  orders:
    columns:
      id: BIGINT
      status: VARCHAR
      customer: {type: VARCHAR, path: customer.name}
      amount: BIGINT
    list:
      path: /orders
      records: data
      filters:
        status: {eq: state}
      pagination: {parameter: after, next: meta.next}
    get:
      path: /orders/{id}
      records: data
      not_found: 404
"""
ROWS = [
    dict(id=1, status="paid", amount=10, customer=dict(name="Alice")),
    dict(id=2, status="open", amount=20, customer=None),
    dict(id=3, status="paid", amount=30, customer=dict(name="Иван")),
]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        self.server.headers_seen.append(self.headers)
        code, data, *headers = self.server.reply(self.path)
        self.send_response(code)
        for name, value in (headers[0] if headers else {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())


def respond(path):
    if path.startswith("/api/orders/"):
        key = int(path.split("/")[-1])
        return next(((200, {"data": row}) for row in ROWS if row["id"] == key), (404, {}))
    # Intentionally ignore filters. DuckDB must still evaluate the full predicate.
    if "after=" in path:
        return 200, {"data": ROWS[1:], "meta": {"next": None}}
    return 200, {"data": ROWS[:1], "meta": {"next": "a+b&c"}}


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        self.server.requests = self.urls = []
        self.server.headers_seen = []
        self.server.reply = respond

    def query(self, sql, manifest=MANIFEST, error=None, table="orders"):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "rest.yaml"
            config.write_text(manifest.replace("PORT", str(self.server.server_port)))
            result = subprocess.run(
                [os.environ.get("DUCKDB", "duckdb"), "-no-agent", "-unsigned",
                 "-init", os.devnull, "-batch", "-bail", "-json", "-c",
                 f"LOAD '{EXT}'; CREATE VIEW orders AS FROM rest_scan('{table}'); {sql}"],
                capture_output=True, text=True, timeout=15,
                env=dict(os.environ, REST_MANIFEST=str(config)),
            )
        if error:
            self.assertGreater(result.returncode, 0, result.stderr)
            self.assertIn(error, result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)


class RestTest(Fixture):
    def test_bind_without_http(self):
        result = self.query("DESCRIBE orders")
        self.assertEqual([r["column_type"] for r in result], ["BIGINT", "VARCHAR", "VARCHAR", "BIGINT"])
        self.assertEqual(self.urls, [])

    def test_lookup_and_recheck(self):
        self.assertEqual(self.query("SELECT customer FROM orders WHERE id=2"), [{"customer": None}])
        self.assertEqual(self.query("SELECT count(*) n FROM orders WHERE id=1 AND status='open'"), [{"n": 0}])
        self.assertEqual(self.query("SELECT count(*) n FROM orders WHERE id=99"), [{"n": 0}])
        self.assertEqual(self.urls, ["/api/orders/2", "/api/orders/1", "/api/orders/99"])

    def test_page_and_residual(self):
        sql = "SELECT customer FROM orders WHERE status='paid' AND amount>15 LIMIT 1"
        self.assertEqual(self.query(sql), [{"customer": "Иван"}])
        self.assertEqual(self.urls, ["/api/orders?state=paid", "/api/orders?state=paid&after=a%2Bb%26c"])

    def test_or_matches_local(self):
        sql = """WITH expected(id,status) AS (VALUES (1,'paid'),(2,'open'),(3,'paid'))
                 SELECT (SELECT list(id ORDER BY id) FROM orders WHERE id=1 OR status='open')
                      = (SELECT list(id ORDER BY id) FROM expected WHERE id=1 OR status='open') AS ok"""
        self.assertEqual(self.query(sql), [{"ok": True}])
        self.assertEqual(self.urls, ["/api/orders", "/api/orders?after=a%2Bb%26c"])

    def test_independent_scans(self):
        self.assertEqual(self.query("SELECT a.customer, b.amount FROM orders a, orders b WHERE a.id=3 AND b.id=1"),
                         [{"customer": "Иван", "amount": 10}])
        self.assertCountEqual(self.urls, ["/api/orders/1", "/api/orders/3"])

    def test_cycle(self):
        self.server.reply = lambda _: (200, {"data": [], "meta": {"next": "repeat"}})
        self.query("FROM orders", error="repeated cursor")
        self.assertEqual(len(self.urls), 2)

    def test_invalid(self):
        self.query("FROM orders", MANIFEST.replace("status: {eq", "typo: {eq"), error="unknown filter")
        self.assertFalse(self.urls)
        for code, body, error in [(404, {}, "HTTP 404"), (200, {}, "records"),
                                  (200, {"data": []}, "cursor"),
                                  (200, {"data": [{"id": "bad"}], "meta": {"next": None}}, "id")]:
            self.server.reply = lambda _: (code, body)
            self.query("FROM orders", error=error)

    def test_large_page(self):
        self.server.reply = lambda _: (200, {"data": ROWS * 2000, "meta": {"next": None}})
        self.assertEqual(self.query("SELECT count(*) n, sum(amount)::BIGINT total FROM orders"), [{"n": 6000, "total": 120000}])
        self.assertEqual(len(self.urls), 1)


if __name__ == "__main__":
    unittest.main()
