"""Exercise a concurrent read and journal write on the same file."""
import fcntl
import shutil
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
            folder = root / "project"
            folder.mkdir()
            (folder / ".lock").touch()
            token = root / "token"
            token.write_text("b"*64)
            spec = {"managed":True, "ownerSchema":"dp_notes", "storage":{"driver":"duckdb","path":"project.duckdb"},
                    "journals":{"mark":{"table":"edits","columns":["id"]}},
                    "schema":{"schema":{"collections":[{"name":"feed","type":"row"},
                                                       {"name":"activity","type":"probe"}],
                              "object_types":{"row":{"fields":{"n":{},"waited":{}}},
                                              "probe":{"fields":{"busy":{}}}}}}}
            grants = root / "grants/notes"
            grants.mkdir(parents=True)
            grant = grants / "offline.json"
            grant.write_text(json.dumps({"origin":"https://offline.invalid","token":"test",
                                         "revision":"v1","nonce":"1"}))
            grant.chmod(0o600)
            rest = {"offline":{"schema":"remote","revision":"v1","spec":{"cache_ttl_seconds":60}}}
            (root / "notes.json").write_text(json.dumps(dict(spec, rest=rest)))
            (root / "peer.json").write_text(json.dumps(dict(spec, ownerSchema="dp_peer")))
            subprocess.run([os.environ["DUCKDB"], "-no-agent","-init",os.devnull,
                            folder / "project.duckdb","-c","""
              create schema dp_peer;
              create table dp_peer.edits(uuid varchar primary key, created_at varchar, id bigint);
              create schema dp_notes;
              set schema = dp_notes;
              create table edits(uuid varchar primary key, created_at varchar, id bigint);
              create view feed as select count(*) n, sleep_ms(1000) is null as waited from dp_peer.edits;
              create view activity as select count(distinct connection_id) > 1 as busy
                  from duckdb_live_query_metrics();"""], check=True)
            binary = EXT.parent / "debug/query"
            with subprocess.Popen([binary,"serve"], stdout=subprocess.PIPE,env=dict(os.environ,
                    REST_GRANTS_DIR=str(root / "grants"),DUCKDB_TOKEN_FILE=str(token),DUCKDB_FILES=work,DUCKDB_REGISTRY=work,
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

                    endpoint = "/internal/peer/journal"
                    event = {"action":"append","events":[{"type":"mark","uuid":"u","created_at":"now","id":1}]}
                    description = post(endpoint,{"action":"describe","type":"mark"},token.read_text())
                    event["contracts"] = {"mark": description["contract"]}
                    with self.assertRaises(HTTPError) as err:
                        post("/internal/notes/journal",event,token.read_text())
                    err.exception.close()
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
                        self.assertEqual(read("feed", "n"), [{"n":0}])
                        # Queue a peer append during the same locked copy/replace used by dbt.
                        with (folder / ".lock").open() as maintenance:
                            fcntl.flock(maintenance, fcntl.LOCK_EX)
                            db = folder / "project.duckdb"
                            staging = root / "project.duckdb"
                            shutil.copyfile(db, staging)
                            event["events"][0]["uuid"] = "queued"
                            queued = pool.submit(post, endpoint, event, token.read_text())
                            time.sleep(0.15)
                            self.assertFalse(queued.done())
                            os.replace(staging, db)
                        self.assertEqual(queued.result(), {"inserted":1})
                        event["events"][0]["uuid"] = "u"
                        self.assertEqual(read("feed", "n"), [{"n":1}])
                        first = pool.submit(read, "feed", "n", "waited")
                        await_reader(first)
                        self.assertEqual(post(endpoint,event,token.read_text()),{"inserted":1})
                        self.assertFalse(first.done())
                        self.assertEqual(first.result(),[{"n":1,"waited":True}])
                        self.assertEqual(read("feed", "n"), [{"n":2}])
                        last = pool.submit(read, "feed", "n", "waited")
                        await_reader(last)
                        event["events"][0]["uuid"] = "v"
                        self.assertEqual(post(endpoint,event,token.read_text()),{"inserted":1})
                        server.terminate()
                        with self.assertRaises(subprocess.TimeoutExpired):
                            server.wait(timeout=0.15)
                        self.assertEqual(last.result(),[{"n":2,"waited":True}])
                    self.assertEqual(server.wait(timeout=5),0)
                    self.assertFalse((folder / "project.duckdb.wal").exists())
                    check = subprocess.check_output([os.environ["DUCKDB"], "-no-agent","-init",os.devnull,
                        "-readonly","-json",folder / "project.duckdb","-c","select count(*) n, (select count(*) from dp_notes.edits) own_rows from dp_peer.edits"])
                    self.assertEqual(json.loads(check),[{"n":3,"own_rows":0}])
                finally:
                    server.kill()
