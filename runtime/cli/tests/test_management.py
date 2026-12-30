import http.client
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile

CLI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLI))
sys.path.insert(0, str(CLI.parent / "data/scripts"))
from compile_resources import compile_application
from management import make_server

TOKEN = "a" * 40


def package(source="run()", *, fields=None, **extra):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as archive:
        archive.writestr("index.json", json.dumps({
            "manifestVersion": 1, "version": "0.1.0", "id": "demo", "ui": {"script": "ui/app.js"}, "queries": [],
            **(fields or {}),
        }))
        archive.writestr("ui/app.js", source)
        for name, value in extra.items():
            archive.writestr(name, value)
    return result.getvalue()


class ManagementStateTest(unittest.TestCase):
    def test_exclusive_lock_and_atomic_job_updates(self):
        import management

        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            job = state / "jobs/job.json"
            with management.instance_lock(state):
                management.write_json_atomic(job, {"status": "pending"})
                with self.assertRaises(RuntimeError), management.instance_lock(state):
                    self.fail("A second writer acquired the instance lock")
            with management.instance_lock(state):
                with job.open() as previous:
                    management.write_json_atomic(job, {"status": "done"})
                    self.assertEqual(json.load(previous), {"status": "pending"})
                self.assertEqual(json.loads(job.read_text()), {"status": "done"})


class ManagementTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.library = self.root / "library"
        self.library.mkdir()
        self.work = self.root / "work"
        self.state = self.work / ".runtime/local"
        self.state.mkdir(parents=True)
        (self.work / "main").mkdir()
        self.source = self.root / "source"
        with zipfile.ZipFile(io.BytesIO(package(fields={"id": "main"}))) as archive:
            archive.extractall(self.source)
        self.binding = self.state / "instance.json"
        self.binding.write_text(json.dumps({
            "instance": "local", "resource": "main", "source": str(self.source), "revision": "seed", "store": str(self.library),
        }))
        compile_application(self.source, self.state / "compiled", "main", "local")
        import manage
        manage.application_storage(self.source, self.state, self.state / "compiled", "main", register=True)
        self.front = self.state / "compiled/frontend"
        self.url = "http://127.0.0.1:3281/org/app"
        self.mock("management_backend.require_healthy")
        self.stop = self.mock("manage.stop_runtime")
        self.start = self.mock("manage.start_runtime")
        self.server = make_server(self.state, TOKEN, 0, self.url)
        self.server.store.instance = "local"
        self.port = self.server.server_port
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def mock(self, name):
        context = patch(name)
        self.addCleanup(context.stop)
        return context.start()

    def cli(self, *args, success=True):
        env = dict(os.environ, DATAPATH_MANAGEMENT_TOKEN=TOKEN, HOME=str(self.root),
                   DATAPATH_MANAGEMENT_PORT=str(self.port))
        result = subprocess.run([sys.executable, "-B", CLI / "datapath.py", "manage", "--base-path", "/org/app", *args],
                                text=True, capture_output=True, env=env)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result.stdout

    def request(self, method="GET", path="/api/resources/demo", body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, "/org/app" + path if path.startswith("/api") else path, body, {"Authorization": "Bearer " + TOKEN,
                         "Content-Type": "application/zip", **headers})
            response = conn.getresponse()
            return response.status, json.loads(response.read()), response.headers
        finally:
            conn.close()

    def wait(self, response):
        status, data, headers = response
        if status != 202:
            return status, data
        self.assertTrue(headers["Location"].startswith("/org/app/api/operations/"))
        for _ in range(250):
            _, job, _ = self.request("GET", headers["Location"])
            if job["status"] in ("failed", "succeeded"):
                return job["httpStatus"], job
            time.sleep(.02)
        self.fail("job never finished")

    def tag(self, key="main"):
        status, info, headers = self.request("GET", "/api/resources/" + key)
        self.assertEqual(status, 200, info)
        self.assertEqual(headers["ETag"], '"' + info["revision"] + '"')
        return headers["ETag"]

    def replace(self, key, tag, body):
        response = self.request("PUT", "/api/resources/" + key, body, **{"If-Match": tag})
        self.assertEqual(response[0], 202, response[1])
        code, result = self.wait(response)
        self.assertEqual(code, 200, result)
        return self.tag(key)

    def test_cli_and_compiled_revision(self):
        folder = self.root / "demo"
        with zipfile.ZipFile(io.BytesIO(package())) as archive:
            archive.extractall(folder)
        self.cli("validate", folder)
        self.assertEqual(self.request()[0], 404)
        self.cli("deploy", folder, "--create", success=False)
        self.stop.assert_not_called()
        self.cli("deploy", folder, "--if-match", self.tag())
        self.assertIn("demo", self.cli("list"))
        self.assertIn(self.url, self.cli("info", "demo"))
        (folder / "ui/app.js").write_text("updated()")
        self.cli("deploy", folder, "--if-match", self.tag("demo"))
        pointer = json.loads((self.front / "revision.json").read_text())
        index = json.loads((self.front / pointer["index"]).read_text())
        asset, = index["resources"]
        self.assertEqual(asset["id"], "demo")
        self.assertEqual(json.loads((self.front / asset["file"]).read_text())["ui"]["source"], "updated()")

    def test_full_replacement_publishes_only_one_root_and_preserves_sources(self):
        old = json.loads((self.front / "revision.json").read_text())
        (self.source / "private.txt").write_text("local edits")
        before = {p: p.read_bytes() for p in self.source.rglob("*") if p.is_file()}
        tag = self.replace("demo", self.tag(), package("demo()"))
        self.assertEqual(self.request("GET", "/api/resources/main")[0], 404)
        info, = self.request("GET", "/api/resources")[1]["resources"]
        self.assertEqual(info["id"], "demo")
        self.assertEqual(info["url"].rstrip("/"), self.url)
        self.assertFalse((self.front / old["index"]).exists())
        self.assertFalse((self.front / "resources/main.json").exists())
        record, = json.loads((self.state / "compiled/resources.json").read_text())
        active = json.loads(self.binding.read_text())
        self.assertEqual(record["id"], active["resource"])
        self.assertEqual(record["path"], active["source"])
        source = Path(active["source"])
        self.assertTrue(source.is_relative_to(self.work))
        self.assertEqual((source / "ui/app.js").read_text(), "demo()")
        self.assertFalse((source / "private.txt").exists())
        self.replace("main", tag, package("newMain()", fields={"id": "main"}))
        self.assertEqual({p: p.read_bytes() for p in self.source.rglob("*") if p.is_file()}, before)
        self.assertFalse((self.work / "project.json").exists())

    def test_resource_delete_and_create_are_disabled(self):
        tag = self.tag()
        for method, path, body, headers in (
            ("DELETE", "/api/resources/main", None, {"If-Match": tag}),
            ("PUT", "/api/resources/demo", package(), {"If-None-Match": "*"}),
        ):
            with self.subTest(method=method):
                status, _ = self.wait(self.request(method, path, body, **headers))
                self.assertIn(status, (400, 404, 405, 428))
                self.assertEqual(self.tag(), tag)
        self.stop.assert_not_called()

    def test_delete_only_inactive_data_with_current_tag(self):
        main = self.work / "main/evidence"
        main.write_text("retained")
        path = "/api/resources/main/data"
        old = self.tag()
        self.assertEqual(self.wait(self.request("DELETE", path, **{"If-Match": old}))[0], 409)
        tag = self.replace("demo", old, package())
        self.assertEqual(self.request("DELETE", path, Authorization="")[0], 401)
        self.assertEqual(self.request("DELETE", path)[0], 428)
        self.assertEqual(self.wait(self.request("DELETE", path, **{"If-Match": old}))[0], 412)
        self.assertEqual(main.read_text(), "retained")
        demo = self.work / "demo/evidence"
        demo.parent.mkdir(exist_ok=True)
        demo.write_text("active")
        headers = {"If-Match": tag, "Idempotency-Key": "delete-main"}
        result = self.wait(self.request("DELETE", path, **headers))
        self.assertEqual(result[0], 200, result)
        self.assertFalse(main.parent.exists())
        self.assertEqual(demo.read_text(), "active")
        self.assertTrue(self.source.exists())
        self.assertEqual(self.wait(self.request("DELETE", path, **headers)), result)

    def test_delete_refuses_nested_instance_and_retains_all_data(self):
        tag = self.replace("demo", self.tag(), package())
        other = self.work / "main/.runtime/other/instance.json"
        other.parent.mkdir(parents=True)
        other.write_text("existing")
        status, _ = self.wait(self.request("DELETE", "/api/resources/main/data", **{"If-Match": tag}))
        self.assertEqual(status, 409)
        self.assertEqual(other.read_text(), "existing")

    def test_delete_never_follows_a_link_to_another_directory(self):
        tag = self.replace("demo", self.tag(), package())
        outside = self.root / "other"
        outside.mkdir()
        (outside / "evidence").write_text("safe")
        (self.work / "main/linked").symlink_to(outside, target_is_directory=True)
        status, _ = self.wait(self.request("DELETE", "/api/resources/main/data", **{"If-Match": tag}))
        self.assertIn(status, (400, 409, 422))
        self.assertEqual((outside / "evidence").read_text(), "safe")

    def test_slot_warnings_allow_validation_but_bad_slot_declarations_fail(self):
        for names, status in ((["unmatched"], 200), (["duplicate", "duplicate"], 422)):
            body = package(fields={"ui": {"script": "ui/app.js", "slots": {"provides": names}}})
            response = self.request("POST", "/api/resources/demo/validate", body)
            self.assertEqual(response[0], status, response[1])
        self.stop.assert_not_called()
        self.start.assert_not_called()

    def test_release_still_rejects_bad_pins_and_self_grants(self):
        for fields in ({"dependencies": {"peer": "1.x"}}, {"dependencies": {"../peer": "1.0.0"}},
                       {"dependencies": []}, {"workerQueryFields": ["forbidden"]}):
            with self.subTest(fields=fields):
                result = self.request("POST", "/api/resources/demo/validate", package(fields=fields))
                self.assertEqual(result[0], 422)
                self.assertEqual(result[1]["file"], "index.json")

    def test_auth_validation_and_conflicts(self):
        self.assertEqual(self.request(Authorization="")[0], 401)
        self.assertEqual(self.request("PUT", body=package())[0], 428)
        tag = self.tag()
        for body in [b"bad zip", package(**{"../bad": "x"}), package(**{"AGENTS.md": "x"}),
                     package(fields={"id": "other"}), package(**{"dbt/model.sql": "x"})]:
            self.assertEqual(self.wait(self.request("PUT", body=body, **{"If-Match": tag}))[0], 422)
        self.stop.assert_not_called()
        writes = [self.request("PUT", body=package(str(n)), **{"If-Match": tag}) for n in range(2)]
        self.assertEqual(sorted(self.wait(x)[0] for x in writes), [200, 412])
        self.assertEqual(self.request()[0], 200)

    def test_idempotent_replay_and_key_conflict(self):
        headers = {"If-Match": self.tag(), "Idempotency-Key": "release-1"}
        body = package()
        first = self.wait(self.request("PUT", body=body, **headers))
        self.assertEqual(first[0], 200, first)
        tag = self.tag("demo")
        self.assertEqual(self.wait(self.request("PUT", body=body, **headers)), first)
        self.assertEqual(self.request("PUT", body=package("other"), **headers)[0], 409)
        self.assertEqual(self.tag("demo"), tag)

    def test_rejects_retired_routing_field_on_the_manifest(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("index.json", json.dumps({
                "id": "demo", "manifestVersion": 1, "version": "0.1.0", "ui": {"script": "ui/app.js"},
                "queries": [], "routing": {"file": "routes.json"},
            }))
            z.writestr("routes.json", json.dumps({"version": 1, "root": {"id": "home"}}))
            z.writestr("ui/app.js", "run()")
        status, result, _ = self.request("POST", "/api/resources/demo/validate", archive.getvalue())
        self.assertEqual(status, 422)
        self.assertEqual(result["file"], "index.json")

    def test_gateway_failure_reverts_committed_pointer(self):
        old = json.loads((self.front / "revision.json").read_text())
        binding = json.loads(self.binding.read_text())
        tag = self.tag()
        seen = []

        def unavailable(pointer, *args):
            seen.append(pointer)
            raise OSError("gateway unavailable")

        self.server.store.probe = unavailable
        code, _ = self.wait(self.request("PUT", body=package(), **{"If-Match": tag}))
        self.assertEqual(code, 500)
        self.assertNotEqual(seen[0], old)
        self.assertEqual(json.loads((self.front / "revision.json").read_text()), old)
        self.assertEqual(json.loads(self.binding.read_text()), binding)
        self.assertEqual(self.tag(), tag)
        self.assertEqual(self.request()[0], 404)

    def test_old_tag_invalid_after_reactivation(self):
        first = self.tag()
        second = self.replace("demo", first, package())
        current = self.replace("main", second, package(fields={"id": "main"}))
        self.assertNotEqual(first, current)
        self.assertEqual(self.request("PUT", body=package(), **{"If-Match": first})[0], 412)
        self.assertEqual(self.tag(), current)


class ReleaseClientTest(unittest.TestCase):
    def test_conflicting_duplicate_pins_are_rejected_on_both_sides(self):
        from resource_package import pack, unpack, Problem
        manifest = ('{"manifestVersion":1,"id":"demo","version":"1.0.0","queries":[],'
                    '"ui":{"script":"ui/app.js"},"dependencies":{"peer":"1.0.0","peer":"2.0.0"}}')
        body = io.BytesIO()
        with zipfile.ZipFile(body, "w") as archive:
            archive.writestr("index.json", manifest)
            archive.writestr("ui/app.js", "run()")
        with tempfile.TemporaryDirectory() as work:
            source = Path(work) / "source"
            with zipfile.ZipFile(body) as archive:
                archive.extractall(source)
            for operation, args in (
                (pack, (source,)),
                (unpack, (body.getvalue(), Path(work) / "target", "demo")),
            ):
                with self.subTest(operation=operation.__name__):
                    with self.assertRaises(Problem) as failure:
                        operation(*args)
                    self.assertEqual(failure.exception.status, 422)

    def test_budget_pin_round_trips_only_with_backend_trust(self):
        from resource_package import pack, unpack, Problem
        key, body = pack(CLI.parents[1] / "examples/basic/personal_budget")
        with tempfile.TemporaryDirectory() as work:
            target = Path(work) / key
            with self.assertRaisesRegex(Problem, "trusted-backend"):
                unpack(body, target, key)
            self.assertFalse(target.exists())
            manifest = unpack(body, target, key, trusted=True)
            self.assertEqual(manifest["dependencies"], {"uploader": "0.1.0"})
            self.assertEqual(pack(target), (key, body))

    def test_all_basic_resources_round_trip_every_file(self):
        from resource_package import pack, unpack
        manifests = list((CLI.parents[1] / "examples/basic").glob("*/index.json"))
        self.assertEqual(len(manifests), 10)
        for manifest in manifests:
            with self.subTest(root=manifest.parent.name), tempfile.TemporaryDirectory() as work:
                source = manifest.parent
                key, raw = pack(source)
                target = Path(work) / key
                unpack(raw, target, key, trusted=True)
                def contents(root):
                    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
                self.assertEqual(contents(source), contents(target))

    def test_ui_less_and_opaque_assets_and_unsafe_names(self):
        from resource_package import pack, unpack, Problem
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / "in"
            custom = folder / "templates/other content/assets/data.bin"
            custom.parent.mkdir(parents=True)
            custom.write_bytes(b"\xff\x00\xfe")
            (folder / "index.json").write_text(json.dumps({"id":"demo","version":"1.0.0","manifestVersion":1}))
            key, raw = pack(folder)
            out = Path(work) / "out"
            unpack(raw, out, key)
            self.assertEqual((out / custom.relative_to(folder)).read_bytes(), custom.read_bytes())
            (folder / "linked").symlink_to(out)
            with self.assertRaises(Problem):
                pack(folder)
            for path in ("/escape", "x/../escape", "x//file", "x/./file", "a\\b", "C:/file",
                         "INDEX.json", "ui/app.js/other", "private/.env", "rest-connections/secret"):
                target = Path(work) / "invalid"
                with self.subTest(path=path), self.assertRaises(Problem):
                    unpack(package(**{path:b"x"}), target, "demo", trusted=True)
                self.assertFalse(target.exists())

    def test_zip_bytes_are_stable_across_retries(self):
        from resource_package import pack
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            with zipfile.ZipFile(io.BytesIO(package())) as archive:
                archive.extractall(folder)
            (folder / "AGENTS.md").write_text("private")
            with patch("time.localtime", return_value=(2026, 12, 16, 10, 0, 0, 0, 0, 0)):
                first = pack(folder)
            with patch("time.localtime", return_value=(2026, 12, 16, 10, 1, 0, 0, 0, 0)):
                second = pack(folder)
            self.assertEqual(first, second)
            with zipfile.ZipFile(io.BytesIO(first[1])) as archive:
                self.assertEqual(set(archive.namelist()), {"index.json", "ui/app.js"})
