"""Direct NDC contract used by the unmodified /tables browser."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

TARGET = Path(__file__).resolve().parents[1] / "target"


def column(name):
    return {"type":"column", "name":name, "path":[], "arguments":{}}


def eq(name, value):
    return {"type":"binary_comparison_operator", "column":column(name),
            "operator":"_eq", "value":{"type":"scalar", "value":value}}


def order(*items):
    return {"elements":[{"target":column(name), "order_direction":direction} for name, direction in items]}


def post(url, table, fields, **options):
    query = {"fields":{k:{"type":"column","column":k} for k in fields}, **options}
    req = Request(url, json.dumps({"collection":table,"query":query}).encode(),
                  {"Content-Type":"application/json"})
    with urlopen(req, timeout=8) as response:
        return json.load(response)[0]["rows"]


class Browser(unittest.TestCase):
    def test_query_contract(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            db = root / "notes.duckdb"
            subprocess.run([os.environ["DUCKDB"], "-init", os.devnull, "-no-agent", str(db), "-c",
                """create table items as select * from (values (1,'a',1),(2,'a',1),(3,'a',2),
                   (4,'b',3),(5,NULL,4),(6,'O''Brien',1)) t(id,author,score)"""], check=True)
            spec = {"storage":{"driver":"duckdb","path":db.name}, "schema":{"schema":{
                "collections":[{"name":"items","type":"row"}],
                "object_types":{"row":{"fields":{"author":{},"id":{},"score":{}}}}}}}
            (root / "notes.json").write_text(json.dumps(spec))
            with subprocess.Popen([TARGET / "debug/query", "serve"], stdout=subprocess.PIPE,
                    env=dict(os.environ, DUCKDB_REGISTRY=work, DUCKDB_FILES=work, BIND="127.0.0.1:0")) as server:
                try:
                    url = "http://" + server.stdout.readline().decode().strip() + "/ndc/notes/query"
                    def read(**options):
                        return post(url,"items",["id"],**options)
                    self.assertEqual(read(predicate=eq("author","a"),order_by=order(("score","desc"),("id","asc")),
                                          limit=1,offset=1),[{"id":1}])
                    self.assertEqual(read(predicate=eq("author","O'Brien")),[{"id":6}])
                    self.assertEqual(read(predicate=eq("author","' OR TRUE --")),[])
                    null = {"type":"unary_comparison_operator","operator":"is_null","column":column("author")}
                    self.assertEqual(read(predicate={"type":"or","expressions":[null,{"type":"not",
                        "expression":eq("score",1)}]},order_by=order(("id","asc"))),[{"id":3},{"id":4},{"id":5}])
                    for opts in [
                        {"predicate":eq("missing",1)}, {"predicate":dict(eq("id",1),operator="bad")},
                        {"predicate":dict(eq("id",1),column=dict(column("id"),path=[{}]))},
                        {"predicate":dict(eq("id",1),value={"type":"variable","name":"id"})},
                        {"order_by":order(("score","desc;"))}, {"order_by":order(("secret","asc"))},
                        {"order_by":{"elements":[{"target":dict(column("id"),field_path=["foo"]),"order_direction":"asc"}]}}
                    ]:
                        with self.subTest(opts=opts), self.assertRaises(HTTPError) as err:
                            read(limit=0,**opts)
                        variable = opts.get("predicate", {}).get("value", {}).get("type") == "variable"
                        self.assertEqual(err.exception.code, 422 if variable else 400)
                        err.exception.close()
                finally:
                    server.terminate()
