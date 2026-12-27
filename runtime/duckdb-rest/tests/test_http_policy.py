import json
import os
import tempfile
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from pathlib import Path
import subprocess
import time
from test_rest import Fixture, MANIFEST, ROWS


def pages(strategy):
    return MANIFEST.replace("{parameter: after, next: meta.next}", strategy)


class HttpPolicy(Fixture):
    def test_auth_and_origin(self):
        cfg = MANIFEST + "auth: {type: bearer}\n"
        with tempfile.TemporaryDirectory() as work:
            secret = Path(work) / "token.json"
            with patch.dict(os.environ, REST_SECRET_FILE=str(secret)):
                self.query("describe orders", cfg)
                self.query("from orders", cfg, error="credential")
                secret.write_text(json.dumps({"origin":"https://other.invalid","token":"test-secret"}))
                self.query("from orders", cfg, error="origin")
                self.assertFalse(self.urls)
                origin = f"http://127.0.0.1:{self.server.server_port}"
                secret.write_text(json.dumps({"origin":origin, "token":"test-secret"}))
                self.query("from orders where id=2", cfg)
                self.assertEqual(self.server.headers_seen[-1]["Authorization"], "Bearer test-secret")
                self.query("from orders", MANIFEST + "auth: {type: api_key, header: X-API-Key}\n")
                self.assertEqual(self.server.headers_seen[-1]["X-API-Key"], "test-secret")
                self.assertNotIn("test-secret", str(self.urls))
                self.query("from orders", MANIFEST + "auth: {type: api_key, header: Host}\n", error="header")

    def test_instance_configuration(self):
        with patch.dict(os.environ, REST_MANIFEST="/missing"):
            cfg = json.dumps({"manifest":"/missing/config.yaml"})
            self.query(f"SET GLOBAL datapath_rest='{cfg}'; from orders", MANIFEST, error="No such file")

    def test_standalone_version(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "standalone.yaml"
            path.write_text(MANIFEST.replace("PORT",str(self.server.server_port)))
            binary = Path(__file__).resolve().parents[1] / "target/debug/query"
            query = {"fields":{"id":{"type":"column","column":"id"}},"limit":1}
            result = subprocess.run([binary], input=json.dumps({"collection":"orders","query":query}),
                                    env=dict(os.environ,REST_MANIFEST=str(path),REST_MANIFEST_SHA256="0"*64),
                                    capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertFalse(self.urls)

    def test_manifest_version(self):
        with patch.dict(os.environ, REST_MANIFEST_SHA256="0"*64):
            self.query("from orders", MANIFEST, error="manifest changed")
        self.assertFalse(self.urls)

    def test_reserved_user_agent(self):
        self.query("describe orders", MANIFEST + "auth: {type: api_key, header: USER-agent}\n", error="header")

    def test_credential_version(self):
        with tempfile.TemporaryDirectory() as work:
            secret = Path(work) / "token.json"
            origin = f"http://127.0.0.1:{self.server.server_port}"
            secret.write_text(json.dumps({"origin":origin, "token":"rotated"}))
            with patch.dict(os.environ, REST_SECRET_FILE=str(secret), REST_CREDENTIAL_SHA256="0"*64):
                self.query("from orders", MANIFEST + "auth: {type: bearer}\n", error="credential changed")
                self.assertFalse(self.urls)

    def test_registry_rejects_legacy_manifest_before_access(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            schema = {"schema":{"collections":[{"name":"orders","type":"row"}],
                      "object_types":{"row":{"fields":{"id":{}}}}}}
            (root / "old.yaml").write_text(MANIFEST.replace("PORT", str(self.server.server_port)))
            binary = Path(__file__).resolve().parents[1] / "target/debug/query"
            with subprocess.Popen([binary, "serve"], stdout=subprocess.PIPE,
                    env=dict(os.environ, DUCKDB_REGISTRY=work, DUCKDB_FILES=work,
                             BIND="127.0.0.1:0")) as server:
                try:
                    base = "http://" + server.stdout.readline().decode().strip() + "/ndc/old"
                    query = {"fields":{"id":{"type":"column","column":"id"}}}
                    request = Request(base + "/query", json.dumps({"collection":"orders","query":query}).encode(),
                                      {"Content-Type":"application/json"})
                    for storage in ({"manifest":"rest.yaml"}, {"manifest":"rest.yaml","path":"old.duckdb"},
                                    {"manifest":"other.yaml","path":"old.duckdb"}):
                        (root / "old.json").write_text(json.dumps({
                            "storage":{"driver":"duckdb", **storage}, "schema":schema}))
                        for route, endpoint in (("schema", base + "/schema"), ("query", request)):
                            with self.subTest(storage=storage, endpoint=route):
                                with self.assertRaises(HTTPError) as error:
                                    with urlopen(endpoint, timeout=6):
                                        pass
                                with error.exception as response:
                                    self.assertEqual(response.code, 404)
                    self.assertFalse(self.urls)
                finally:
                    server.terminate()

    def test_cli_uncached_credentials_and_rotation(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            origin = f"http://127.0.0.1:{self.server.server_port}"
            manifest = root / "orders.yaml"
            config = MANIFEST + "cache_ttl_seconds: 60\nauth: {type: bearer}\n"
            manifest.write_text(config.replace("PORT", str(self.server.server_port)))
            binary = Path(__file__).resolve().parents[1] / "target/debug/query"

            def read(name):
                query = {"fields":{"id":{"type":"column","column":"id"}}}
                result = subprocess.run([binary], input=json.dumps({"collection":"orders","query":query}),
                         env=dict(os.environ, REST_MANIFEST=str(manifest), REST_SECRET_FILE=str(root / name)),
                         capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                return json.loads(result.stdout)[0]["rows"]

            for name in ("one", "two"):
                (root / name).write_text(json.dumps({"origin":origin, "token":name}))
            expected = [{"id":row["id"]} for row in ROWS]
            with patch.dict(os.environ, REST_SECRET_FILE=str(root / "one")):
                # The CLI must perform both scans even inside one process with TTL set.
                rows = self.query("select id from orders union all select id from orders", config)
                self.assertCountEqual(rows, expected * 2)
            self.assertEqual(len(self.urls), 4)
            self.assertEqual([v["Authorization"] for v in self.server.headers_seen], ["Bearer one"] * 4)
            (root / "one").write_text(json.dumps({"origin":origin, "token":"rotated"}))
            both = Barrier(2, timeout=5)

            def simultaneous(_):
                both.wait()
                return 200, {"data": ROWS, "meta":{"next":None}}

            self.server.reply = simultaneous
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(list(pool.map(read, ["one", "two"])), [expected, expected])
            self.assertEqual(len(self.urls), 6)
            self.assertCountEqual([v["Authorization"] for v in self.server.headers_seen[-2:]],
                                  ["Bearer rotated", "Bearer two"])

    def test_infer_without_http(self):
        def infer(rows):
            return subprocess.run([Path(__file__).resolve().parents[1] / "target/debug/query", "infer", "data.items"],
                input=json.dumps({"data":{"items":rows}}), capture_output=True, text=True)
        result = infer([{"id":"001","price":3,"user":{"name":None}},
                        {"id":"002","price":4.5,"user":{"name":"Li"},"active":False}])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"columns":{"id":"VARCHAR","price":"DOUBLE",
                         "user_name":{"type":"VARCHAR","path":"user.name"},"active":"BOOLEAN"}})
        for rows in ([], [{"n":None}], [{"n":1},{"n":"text"}], [{"n":2**64-1}], [{"n":2**64}],
                     [{"n":-(2**63)-1}], [{"n":2**63-1},{"n":0.5}],
                     [{"id":1,"ID":2}], [{"n":{"x":1}},{"n":1}], [{"items":[]}]):
            self.assertNotEqual(infer(rows).returncode, 0)
        self.assertFalse(self.urls)

    def test_range_hints_rechecked_by_duckdb(self):
        cfg = MANIFEST.replace("status: {eq: state}", "status: {eq: state}\n        amount: {gt: above, gte: min, lt: below, lte: max}")
        for op, param, ids in [(">", "above", [3]),(">=", "min",[2,3]),("<","below",[1]),("<=","max",[1,2])]:
            self.urls.clear()
            self.assertEqual(self.query(f"select id from orders where amount {op} 20 order by id", cfg),
                             [{"id":i} for i in ids])
            self.assertEqual(self.urls, [f"/api/orders?{param}=20", f"/api/orders?{param}=20&after=a%2Bb%26c"])
        self.urls.clear()
        self.assertEqual(self.query("select id from orders where id > 2", cfg), [{"id":3}])
        self.assertEqual(self.urls[0], "/api/orders")
        self.assertEqual(self.query("select id from orders where amount>20 or id=1 order by id", cfg),
                         [{"id":1},{"id":3}])

    def test_page_and_offset(self):
        for kind, start, step in [("page", 1, 1), ("offset", 0, 2)]:
            with self.subTest(kind=kind):
                self.urls.clear()
                self.server.reply = lambda p: (200, {"data": ROWS[:2] if len(self.urls) == 1 else ROWS[2:]})
                cfg = pages(f"{{type: {kind}, parameter: p, start: {start}, size_parameter: n, size: 2}}")
                self.assertEqual(self.query("select id from orders order by id", cfg),
                                 [{"id":1}, {"id":2}, {"id":3}])
                self.assertEqual(self.urls, [f"/api/orders?p={start}&n=2", f"/api/orders?p={start+step}&n=2"])

    def test_exact_multiple_and_bad_page(self):
        cfg = pages("{type: offset, parameter: skip, size_parameter: take, size: 3}")
        self.server.reply = lambda p: (200, {"data": ROWS if "skip=0" in p else []})
        self.assertEqual(self.query("select count(*) n from orders", cfg), [{"n":3}])
        self.assertEqual(self.urls[-1], "/api/orders?skip=3&take=3")
        self.server.reply = lambda p: (200, {"data": ROWS})
        self.query("from orders", cfg.replace("size: 3","size: 1"), error="exceeds requested size")
        self.query("from orders", cfg.replace("size: 3","size: 0"), error="pagination")
        self.query("from orders", cfg.replace("skip","take"), error="pagination")

    def test_retry_same_cursor_and_fail_closed(self):
        cfg = MANIFEST + "retries: 1\n"
        replies = iter([(200, {"data": ROWS[:1], "meta":{"next":"tok"}}),
                        (429, {}, {"Retry-After":"0"}), (200, {"data": ROWS[1:], "meta":{"next":None}})])
        self.server.reply = lambda _: next(replies)
        self.assertEqual(self.query("select count(*) n from orders", cfg), [{"n":3}])
        self.assertEqual(self.urls, ["/api/orders", "/api/orders?after=tok", "/api/orders?after=tok"])
        for code, count in [(401,1),(403,1),(500,2),(503,2)]:
            self.urls.clear()
            self.server.reply = lambda _: (code, {})
            self.query("from orders", cfg, error=f"HTTP {code}")
            self.assertEqual(len(self.urls), count)
        self.server.reply = lambda _: (429, {}, {"Retry-After":"86400"})
        self.query("from orders", cfg, error="Retry-After")
        self.query("from orders", MANIFEST + "retries: 50\n", error="retries")

    def test_clamped_offset_can_advance_to_empty(self):
        cfg = pages("{type: offset, parameter: skip, size_parameter: take, size: 10, stop: empty}")
        replies = iter([ROWS[:2], ROWS[2:], []])
        self.server.reply = lambda _: (200, {"data": next(replies)})
        self.assertEqual(self.query("select count(*) n from orders", cfg), [{"n":3}])
        self.assertEqual(self.urls, [f"/api/orders?skip={n}&take=10" for n in (0, 2, 3)])

    def test_retry_incomplete_transport(self):
        cfg = MANIFEST + "retries: 1\n"
        replies = iter([(200, {}, {"Content-Length":"500"}),
                        (200, {"data": ROWS, "meta":{"next":None}})])
        self.server.reply = lambda _: next(replies)
        self.assertEqual(self.query("select count(*) n from orders", cfg), [{"n":3}])
        self.assertEqual(self.urls, ["/api/orders", "/api/orders"])

    def test_pacing_includes_retries(self):
        times = []
        def reply(_):
            times.append(time.monotonic())
            return (429, {}, {"Retry-After":"0"}) if len(times) == 1 else (200, {"data": ROWS, "meta":{"next":None}})
        self.server.reply = reply
        cfg = MANIFEST + "requests_per_second: 5\nretries: 1\n"
        self.assertEqual(self.query("select count(*) n from orders", cfg), [{"n":3}])
        self.assertGreaterEqual(times[1]-times[0], 0.16)
        self.query("from orders", MANIFEST + "requests_per_second: 0\n", error="requests_per_second")
