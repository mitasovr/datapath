"""Exercise a concurrent read and journal write on the same file."""
import json
import os
import subprocess
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from test_rest import EXT


class Owner(unittest.TestCase):
    def test_write_during_read_and_graceful_shutdown(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            folder = root / "notes"
            folder.mkdir()
            (folder / ".lock").touch()
            token = root / "token"
            token.write_text("b"*64)
            spec = {"managed":True, "storage":{"driver":"duckdb","path":"notes.duckdb"},
                    "journals":{"mark":{"table":"edits","columns":["id"]}},
                    "schema":{"schema":{"collections":[{"name":"feed","type":"row"},
                                                       {"name":"activity","type":"probe"}],
                              "object_types":{"row":{"fields":{"n":{},"waited":{}}},
                                              "probe":{"fields":{"busy":{}}}}}}}
            (root / "notes.json").write_text(json.dumps(spec))
            subprocess.run([os.environ["DUCKDB"], "-no-agent","-init",os.devnull,
                            folder / "notes.duckdb","-c","""
              create table edits(uuid varchar primary key, created_at varchar, id bigint);
              create view feed as select count(*) n, sleep_ms(1000) is null as waited from edits;
              create view activity as select count(distinct connection_id) > 1 as busy
                  from duckdb_live_query_metrics();"""], check=True)
            binary = EXT.parent / "debug/query"
            with subprocess.Popen([binary,"serve"], stdout=subprocess.PIPE,env=dict(os.environ,
                    DUCKDB_TOKEN_FILE=str(token),DUCKDB_FILES=work,DUCKDB_REGISTRY=work,
                    DUCKDB="/missing", BIND="127.0.0.1:0")) as server:
                try:
                    url = "http://" + server.stdout.readline().decode().strip()
                    def post(path, body, key=None):
                        headers = {"Content-Type":"application/json"}
                        if key:
                            headers["Authorization"] = "Bearer " + key
                        req = Request(url+path, json.dumps(body).encode(),headers)
                        with urlopen(req, timeout=4) as response:
                            return json.load(response)

                    def read(table, *fields):
                        query = {"fields":{k:{"type":"column","column":k} for k in fields}}
                        return post("/ndc/notes/query",{"collection":table,"query":query})[0]["rows"]

                    def await_reader(future):
                        # Observe a second active connection before appending to the journal.
                        deadline = time.monotonic() + 3
                        while not future.done() and time.monotonic() < deadline:
                            if read("activity", "busy") == [{"busy":True}]:
                                return
                            time.sleep(0.01)
                        self.fail("concurrent read did not start")

                    endpoint = "/internal/notes/journal"
                    event = {"action":"append","events":[{"type":"mark","uuid":"u","created_at":"now","id":1}]}
                    description = post(endpoint,{"action":"describe","type":"mark"},token.read_text())
                    event["contracts"] = {"mark": description["contract"]}
                    for key in [None,"c"*64]:
                        with self.assertRaises(HTTPError) as err:
                            post(endpoint,event,key)
                        self.assertEqual(err.exception.code,401)
                        err.exception.close()
                    for bad in [{"action":"append","events":[]},{"action":"append","events":[{"type":"other"}]},
                                {"action":"describe","type":"mark","sql":"select 1"}]:
                        with self.assertRaises(HTTPError) as err:
                            post(endpoint,bad,token.read_text())
                        err.exception.close()
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        first = pool.submit(read, "feed", "n", "waited")
                        await_reader(first)
                        self.assertEqual(post(endpoint,event,token.read_text()),{"inserted":1})
                        self.assertFalse(first.done())
                        self.assertEqual(first.result(),[{"n":0,"waited":True}])
                        self.assertEqual(read("feed", "n"), [{"n":1}])
                        last = pool.submit(read, "feed", "n", "waited")
                        await_reader(last)
                        event["events"][0]["uuid"] = "v"
                        self.assertEqual(post(endpoint,event,token.read_text()),{"inserted":1})
                        server.terminate()
                        with self.assertRaises(subprocess.TimeoutExpired):
                            server.wait(timeout=0.15)
                        self.assertEqual(last.result(),[{"n":1,"waited":True}])
                    self.assertEqual(server.wait(timeout=5),0)
                    self.assertFalse((folder / "notes.duckdb.wal").exists())
                    check = subprocess.check_output([os.environ["DUCKDB"], "-no-agent","-init",os.devnull,
                        "-readonly","-json",folder / "notes.duckdb","-c","select count(*) n from edits"])
                    self.assertEqual(json.loads(check),[{"n":2}])
                finally:
                    server.kill()
