"""Read-only checks for an explicitly selected, already running Datapath gateway."""

import argparse
import hashlib
from html.parser import HTMLParser
from http.client import HTTPConnection, HTTPSConnection
import json
import re
import unittest
from urllib.parse import urljoin, urlsplit


class Shell(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.base = None
        self.assets = []
        self.module_scripts = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "base" and "href" in attributes and self.base is None:
            self.base = urljoin(self.page, attributes["href"])
        if tag == "script" and attributes.get("type") == "module":
            source = attributes.get("src")
        elif tag == "link" and attributes.get("rel") in ("stylesheet", "modulepreload"):
            source = attributes.get("href")
        else:
            return
        if source:
            asset = urljoin(self.base or self.page, source)
            self.assets.append(asset)
            if tag == "script":
                self.module_scripts.append(asset)


class GatewayPaths(unittest.TestCase):
    endpoint = None
    resource = None

    def setUp(self):
        if self.endpoint is None:
            self.skipTest("Run this file with --url and --resource to probe a running gateway")
        self.prefix = self.endpoint.path.rstrip("/")
        self.base = self.endpoint._replace(path=self.prefix + "/").geturl()

    def request(self, path, *, status=200, graphql=False, outside=False):
        # Send only to the selected host, without proxies, redirects or ambient credentials.
        connection = HTTPSConnection if self.endpoint.scheme == "https" else HTTPConnection
        client = connection(self.endpoint.hostname, self.endpoint.port, timeout=15)
        target = path if outside else self.prefix + path
        try:
            if graphql:
                client.request("POST", target, b'{"query":"query { __typename }"}',
                               {"Content-Type": "application/json"})
            else:
                client.request("GET", target)
            with client.getresponse() as response:
                self.assertEqual(response.status, status, target)
                return response.headers, response.read()
        finally:
            client.close()

    def test_shell_and_worker(self):
        modules = None
        for route in ("/", "/articles/example/details?view=full"):
            headers, body = self.request(route)
            self.assertEqual(headers.get_content_type(), "text/html")
            self.assertIn("no-store", headers.get("Cache-Control", ""))
            shell = Shell(urljoin(self.base, route[1:]))
            shell.feed(body.decode())
            self.assertEqual(shell.base, self.base, route)
            self.assertTrue(any(src.endswith(".js") for src in shell.module_scripts), route)
            if modules is not None:
                self.assertEqual(shell.assets, modules, route)
            modules = shell.assets
        scripts = []
        for src in modules:
            self.assertTrue(src.startswith(self.base + "assets/"), src)
            headers, body = self.request("/" + src[len(self.base):])
            if src.endswith(".js"):
                scripts.append(body)
            expected = {"text/css"} if src.endswith(".css") else {"application/javascript", "text/javascript"}
            self.assertIn(headers.get_content_type(), expected, src)
            self.assertTrue(body.strip() and not body.lstrip().startswith(b"<"), src)
        headers, body = self.request("/assets/resource-worker-entry.js")
        self.assertIn(headers.get_content_type(), ("application/javascript", "text/javascript"))
        self.assertTrue(body.strip() and not body.lstrip().startswith(b"<"))
        worker = "/assets/resource-worker-entry.js?v=" + hashlib.sha256(body).hexdigest()
        self.assertTrue(any(worker.encode() in script for script in scripts), worker)
        versioned_headers, versioned = self.request(worker)
        self.assertEqual(versioned, body)
        self.assertEqual(versioned_headers.get("Content-Security-Policy"), headers.get("Content-Security-Policy"))
        directives = {part.strip() for part in headers.get("Content-Security-Policy", "").split(";")}
        for name in ("default-src", "connect-src", "worker-src"):
            self.assertIn(f"{name} 'none'", directives)
        for path in ("/assets/obsolete.js", "/assets/obsolete.css", "/runtime/missing.json"):
            self.request(path, status=404)

    def test_single_resource_revision(self):
        def config(path):
            headers, body = self.request("/runtime/" + path)
            self.assertIn("no-store", headers.get("Cache-Control", ""), path)
            return json.loads(body)

        pointer = config("revision.json")
        self.assertRegex(pointer["revision"], r"^[0-9a-f]{64}$")
        snapshot = "snapshots/" + pointer["revision"] + "/"
        self.assertEqual(pointer["index"], snapshot + "index.json")
        for directory in ("", snapshot):
            index = config(directory + "index.json")
            self.assertEqual([entry["id"] for entry in index["resources"]], [self.resource])
            self.assertEqual(index["defaultResource"], self.resource)
            filename = index["resources"][0]["file"]
            self.assertEqual(filename, f"{directory}resources/{self.resource}.json")
            self.assertEqual(config(filename)["id"], self.resource)

    def test_services_and_mount_boundary(self):
        headers, _ = self.request("/health")
        self.assertNotEqual(headers.get_content_type(), "text/html")
        _, body = self.request("/graphql", graphql=True)
        self.assertEqual(json.loads(body), {"data": {"__typename": "Query"}})
        if self.prefix:
            for path in ("/", "/health", "/graphql", "/api/forms", "/api/rest-connections",
                         "/runtime/revision.json", "/assets/resource-worker-entry.js",
                         self.prefix + "-other/runtime/revision.json"):
                if not path.startswith(self.prefix + "/"):
                    self.request(path, status=404, outside=True, graphql=path == "/graphql")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Gateway endpoint including its optional mount path")
    parser.add_argument("--resource", required=True, help="Expected resource ID")
    args = parser.parse_args()
    endpoint = urlsplit(args.url)
    if (endpoint.scheme not in ("http", "https") or not endpoint.hostname or endpoint.username is not None
            or endpoint.query or endpoint.fragment or not re.fullmatch(r"(/[A-Za-z0-9][A-Za-z0-9._~-]*)*/?", endpoint.path)):
        parser.error("Use an HTTP(S) gateway URL without credentials, query or fragment")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", args.resource):
        parser.error("Expected a lowercase resource ID")
    GatewayPaths.endpoint = endpoint
    GatewayPaths.resource = args.resource
    unittest.main(argv=[__file__], verbosity=2)
