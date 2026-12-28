import json
from pathlib import Path
import tempfile
import unittest

from runtime.contracts.connections import bindings, duckdb_storage


class RestConnections(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "rest").mkdir()
        self.file = self.root / "rest/crm.json"
        self.spec = {
            "parameters": {"key": {"type": "secret", "label": "API key", "required": True}},
            "auth": {"type": "api_key", "header": "X-API-Key", "parameter": "key"},
            "check": {"table": "orders", "operation": "list"},
            "tables": {"orders": {"columns": {"id": "BIGINT"},
                                   "list": {"path": "/orders", "records": "items"}}},
        }
        self.index = {
            "restConnectors": {"crm": {"file": "rest/crm.json"}},
            "restConnections": {name: {"restConnector": "crm", "prefill": {"domain": "api.example.org"}}
                                for name in ("north", "south")},
            "storage": {"driver": "duckdb", "path": "sales.duckdb", "restMounts": [
                {"restConnection": name, "schema": "crm_" + name} for name in ("north", "south")]},
        }

    def compile(self):
        from runtime.contracts.rest import rest_bindings
        self.file.write_text(json.dumps(self.spec))
        self.assertTrue(duckdb_storage(self.index))
        return rest_bindings(self.root, self.index)

    def test_isolated_instances(self):
        self.assertEqual(bindings(self.root, self.index), {})
        result = self.compile()
        self.assertEqual(set(result), {"north", "south"})
        self.assertEqual(result["north"]["schema"], "crm_north")
        self.assertNotEqual(result["north"]["revision"], result["south"]["revision"])
        self.index["restConnections"]["north"].pop("prefill")
        self.assertEqual(result["north"]["revision"], self.compile()["north"]["revision"])
        self.spec["tables"]["orders"]["list"]["path"] = "/v2/orders"
        self.assertNotEqual(result["north"]["revision"], self.compile()["north"]["revision"])

    def test_invalid_declarations(self):
        for obj, key, value in [
            (self.spec, "cache_ttl_seconds", 99999),
            (self.spec["tables"]["orders"]["list"], "filters", {"missing":{"eq":"customer"}}),
            (self.spec["tables"]["orders"], "columns", {"id":"INVALID"}),
            (self.spec, "base_url", "https://example.org"),
            (self.spec, "parameters", {"domain": {"type": "secret"}}),
            (self.spec, "check", {"table": "missing", "operation": "list"}),
            (self.spec["auth"], "header", "Host"),
            (self.index["restConnections"]["north"], "prefill", {"key": "hidden"}),
            (self.index["restConnections"]["north"], "enabled", True),
            (self.index["storage"]["restMounts"][0], "schema", "crm_south"),
            (self.index["storage"]["restMounts"][0], "restConnection", "missing"),
            (self.index["restConnectors"]["crm"], "file", "../crm.json"),
        ]:
            with self.subTest(key=key):
                saved = obj.copy()
                obj[key] = value
                with self.assertRaises(ValueError):
                    self.compile()
                obj.clear()
                obj.update(saved)
        for path in ["https://bad", "//bad", "/\\bad", "/x#bad", "/../admin", "/${host}/x"]:
            self.spec["tables"]["orders"]["list"]["path"] = path
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.compile()

    def test_package_and_reserved_schema(self):
        from runtime.contracts.rest import rest_bindings
        from runtime.cli.resource_package import files_for
        index = dict(self.index, manifestVersion=1, version="0.1.0",id="sales",ui={"script":"ui/app.js"},queries=[])
        self.assertIn("rest/crm.json", files_for(index, trusted=True))
        self.assertEqual(self.compile()["north"]["spec"]["auth"]["parameter"], "key")
        index["storage"]["restMounts"][0]["schema"] = "main"
        with self.assertRaises(ValueError):
            rest_bindings(self.root, index)

    def test_news(self):
        from runtime.contracts.rest import rest_bindings
        news = Path(__file__).resolve().parents[3] / "examples/basic/.datapath/resources/hacker_news"
        index = json.loads((news / "index.json").read_text())
        self.assertNotIn("manifest", index["storage"])
        hn = rest_bindings(news, index)["algolia"]
        self.assertEqual(hn["prefill"], {"domain": "hn.algolia.com"})
        self.assertEqual(hn["spec"]["check"], {"table": "front_page", "operation": "list"})
        self.assertIn("hn.front_page", (news / "dbt/models/live_stories.sql").read_text())
