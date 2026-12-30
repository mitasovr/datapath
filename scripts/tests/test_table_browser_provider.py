"""Verify the table browser compiles without a registered provider."""

import json
import re
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
BASIC = ROOT / "examples/basic"
BROWSER = BASIC / "table_browser"
sys.path.insert(0, str(ROOT / "runtime/data/scripts"))
from compile_resources import compile_application


def read(path):
    return json.loads(path.read_text())


class TableBrowserProviderTest(unittest.TestCase):
    def compile(self, *additional_resources):
        with tempfile.TemporaryDirectory() as work:
            workspace = Path(work)
            store = workspace / "store"
            store.mkdir()
            for name in additional_resources:
                folder = store / name / "0.1.0"
                folder.mkdir(parents=True)
                (folder / "index.json").write_text(json.dumps({
                    "manifestVersion": 1, "version": "0.1.0", "id": name,
                }))
            output = workspace / "compiled"
            compile_application(BROWSER, output, "table_browser", "test", store)
            return read(output / "frontend/resources/table_browser.json")

    def test_browser_declares_no_provider_or_grant(self):
        browser = read(BROWSER / "index.json")
        self.assertEqual(browser["id"], "table_browser")
        self.assertFalse(browser.get("dependencies"))
        self.assertNotIn("workerQueryFields", browser)
        self.assertFalse((BROWSER / "templates").exists())

    def test_browser_sources_and_bundle_do_not_embed_providers(self):
        self.assertTrue((BROWSER / "ui/bundle.js").is_file())
        providers = [path.parents[1].name for path in BASIC.glob("*/hasura/subgraph.json")
                     if "browse_table" in path.read_text()]
        self.assertTrue({"tasktracker", "uploader", "personal_budget", "hacker_news"} <= set(providers))
        for resource in providers:
            name = r"[ _-]?".join(map(re.escape, resource.split("_")))
            for path in (BROWSER / "ui").rglob("*"):
                if path.is_file():
                    with self.subTest(asset=path.name, provider=resource):
                        self.assertIsNone(re.search(rf"\b{name}(?:__|\b)", path.read_text(), re.I))

    def test_browser_is_independent_of_installed_resources(self):
        browser = self.compile()
        self.assertEqual(browser, self.compile("warehouse", "orders"))
        self.assertEqual(browser["queries"], {})
        self.assertNotIn("workerQueryFields", browser)

        self.assertTrue(browser["ui"]["source"])
        self.assertTrue(browser["ui"]["styles"])
        self.assertNotIn("routes", browser)
