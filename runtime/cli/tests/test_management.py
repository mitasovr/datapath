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
from compile_resources import compile_project
from project_binding import ProjectBinding
from management import make_server

TOKEN = "a" * 40


def package(source="run()", **extra):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as archive:
        archive.writestr("index.json", json.dumps({
            "manifestVersion": 1, "version": "0.1.0", "id": "demo", "ui": {"script": "ui/app.js"}, "queries": [],
        }))
        archive.writestr("ui/app.js", source)
        for name, value in extra.items():
            archive.writestr(name, value)
    return result.getvalue()


class ManagementTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.state = root / "state"
        self.project = root / ".datapath"
        self.cli("init", root)
        ProjectBinding(self.state).bind(self.project, watch=False)
        compile_project(self.project, self.state / "compiled")
        self.server = make_server(self.state, TOKEN, 0, "http://127.0.0.1:3281")
        self.port = self.server.server_port
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def cli(self, *args):
        env = dict(os.environ, DATAPATH_MANAGEMENT_TOKEN=TOKEN,
                   DATAPATH_MANAGEMENT_PORT=str(getattr(self, "port", 0)))
        result = subprocess.run([sys.executable, CLI / "datapath.py", *args],
                                text=True, capture_output=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def request(self, method="GET", path="/api/resources/demo", body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body, {"Authorization": "Bearer " + TOKEN,
                         "Content-Type": "application/zip", **headers})
            response = conn.getresponse()
            return response.status, json.loads(response.read()), response.headers
        finally:
            conn.close()

    def wait(self, response):
        status, data, headers = response
        if status != 202:
            return status, data
        for _ in range(250):
            _, job, _ = self.request("GET", headers["Location"])
            if job["status"] in ("failed", "succeeded"):
                return job["httpStatus"], job
            time.sleep(.02)
        self.fail("job never finished")

    def test_cli_and_compiled_revision(self):
        folder = self.project.parent / "demo"
        with zipfile.ZipFile(io.BytesIO(package())) as z:
            z.extractall(folder)
        self.cli("manage", "validate", folder)
        self.assertEqual(self.request()[0], 404)
        self.cli("manage", "deploy", folder, "--create")
        self.assertIn("demo", self.cli("manage", "list"))
        self.assertIn("/demo", self.cli("manage", "info", "demo"))
        tag = self.request()[2]["ETag"]
        (folder / "ui/app.js").write_text("updated()")
        self.cli("manage", "deploy", folder, "--if-match", tag)
        front = self.state / "compiled/frontend"
        index = json.loads((front / json.loads((front / "revision.json").read_text())["index"]).read_text())
        asset = next(x["file"] for x in index["resources"] if x["id"] == "demo")
        self.assertEqual(json.loads((front / asset).read_text())["ui"]["source"], "updated()")
        self.cli("manage", "delete", "demo", "--if-match", self.request()[2]["ETag"])
        self.assertEqual(self.request()[0], 404)
        self.assertFalse((self.project / "resources/demo").exists())

    def test_auth_validation_and_conflicts(self):
        self.assertEqual(self.request(Authorization="")[0], 401)
        self.assertEqual(self.request("PUT", body=package())[0], 428)
        create = {"If-None-Match": "*"}
        for body in [b"bad zip", package(**{"../bad": "x"}), package(**{"AGENTS.md": "x"}),
                     package(**{"dbt/model.sql": "x"})]:
            self.assertEqual(self.wait(self.request("PUT", body=body, **create))[0], 422)
        self.assertEqual(self.wait(self.request("PUT", body=package(), **create))[0], 201)
        tag = self.request()[2]["ETag"]
        writes = [self.request("PUT", body=package(str(n)), **{"If-Match": tag}) for n in range(2)]
        self.assertEqual(sorted(self.wait(x)[0] for x in writes), [200, 412])
        self.assertEqual(self.wait(self.request("DELETE", **{"If-Match": tag}))[0], 412)
        self.assertEqual(self.request()[0], 200)

    def test_failed_publication_restores_project(self):
        before = (self.project / "project.json").read_bytes()
        with patch("management.install_frontend", side_effect=OSError("failure")):
            result = self.wait(self.request("PUT", body=package(), **{"If-None-Match": "*"}))
        self.assertEqual(result[0], 500)
        self.assertEqual((self.project / "project.json").read_bytes(), before)
        self.assertFalse((self.project / "resources/demo").exists())

    def test_create_replay_and_offline_edit(self):
        headers = {"If-None-Match": "*", "Idempotency-Key": "release-1"}
        body = package()
        _, first = self.wait(self.request("PUT", body=body, **headers))
        _, retry = self.wait(self.request("PUT", body=body, **headers))
        self.assertEqual(retry["operation"], first["operation"])
        self.assertEqual(self.request("PUT", body=package("other"), **headers)[0], 409)
        tag = self.request()[2]["ETag"]
        script = self.project / "resources/demo/ui/app.js"
        script.write_text("local edits")
        response = self.request("PUT", body=package("overwrite"), **{"If-Match": tag})
        self.assertEqual(self.wait(response)[0], 409)
        self.assertEqual(script.read_text(), "local edits")

    def test_local_edit_lock(self):
        from management import project_lock
        from project_resources import ProjectResources
        with project_lock(self.project):
            with self.assertRaisesRegex(RuntimeError, "already managed"):
                ProjectResources(self.project).set_prefix("main", "changed")

    def test_bad_routes_are_diagnostics(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("index.json", json.dumps({
                "id": "demo", "manifestVersion": 1, "version": "0.1.0", "ui": {"script": "ui/app.js"},
                "queries": [], "routing": {"file": "routes.json"},
            }))
            z.writestr("routes.json", "{}")
            z.writestr("ui/app.js", "run()")
        status, result, _ = self.request("POST", "/api/resources/demo/validate", archive.getvalue())
        self.assertEqual(status, 422)
        self.assertEqual(result["file"], "routes.json")

    def test_gateway_failure_reverts_committed_pointer(self):
        front = self.state / "compiled/frontend"
        old = json.loads((front / "revision.json").read_text())
        seen = []

        def unavailable(pointer, prefix):
            seen.append((pointer, prefix))
            raise OSError("gateway unavailable")

        self.server.store.probe = unavailable
        code, _ = self.wait(self.request("PUT", body=package(), **{"If-None-Match": "*"}))
        self.assertEqual(code, 500)
        self.assertEqual(seen[-1][1], "demo")
        self.assertNotEqual(seen[-1][0], old)
        self.assertEqual(json.loads((front / "revision.json").read_text()), old)
        self.assertEqual(self.request()[0], 404)

    def test_old_tag_invalid_after_recreation(self):
        create = {"If-None-Match": "*"}
        self.assertEqual(self.wait(self.request("PUT", body=package(), **create))[0], 201)
        tag = self.request()[2]["ETag"]
        self.assertEqual(self.wait(self.request("DELETE", **{"If-Match": tag}))[0], 200)
        self.assertEqual(self.wait(self.request("PUT", body=package(), **create))[0], 201)
        self.assertNotEqual(self.request()[2]["ETag"], tag)
        self.assertEqual(self.request("DELETE", **{"If-Match": tag})[0], 412)


class ReleaseClientTest(unittest.TestCase):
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
