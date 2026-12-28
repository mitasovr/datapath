"""An offline bind may read a schema, never an address from prefill."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_rest import EXT


class Mounts(unittest.TestCase):
    def test_isolated_bind_and_blocked_scan(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            registry = root / "orders.json"
            registry.write_text(json.dumps({"rest": {
                name: {"schema": name, "revision": name, "prefill": {"domain":"127.0.0.1"},
                       "spec":{"tables":{"orders":{"columns":{"id":kind},"list":{"path":"/orders"}}}}}
                for name, kind in [("north", "BIGINT"), ("south", "VARCHAR")]}}))

            def run(sql):
                return subprocess.run([os.environ["DUCKDB"],"-no-agent","-unsigned","-init",os.devnull,
                    "-json","-c",f"LOAD '{EXT}'; {sql}"],capture_output=True, text=True,
                    env=dict(os.environ,REST_MOUNTS=str(registry),REST_MANIFEST="/missing"))

            result = run("describe select n.id a, s.id b from rest_scan('north.orders') n, rest_scan('south.orders') s")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([x["column_type"] for x in json.loads(result.stdout)], ["BIGINT","VARCHAR"])
            for name in ("orders", "unknown.orders", "north.missing"):
                self.assertNotEqual(run(f"describe select * from rest_scan('{name}')").returncode, 0)
            denied = run("select * from rest_scan('north.orders')")
            self.assertNotEqual(denied.returncode, 0)
            self.assertIn("requires approval", denied.stderr)
            # Even a reused alias must not bind a previous owner's view.
            registry.write_text(json.dumps(dict(json.loads(registry.read_text()),ownerSchema="dp_alpha")))
            for token in ("north.orders", "dp_other.north.orders"):
                self.assertNotEqual(run(f"describe select * from rest_scan('{token}')").returncode, 0)
            self.assertEqual(run("describe select * from rest_scan('dp_alpha.north.orders')").returncode, 0)
