import json
import unittest
from unittest.mock import patch

from test_detail import extract, ID, item


class MaskingTest(unittest.TestCase):
    def extract_command(self, cmd, fallback=False):
        event = item("CommandExecution", command=cmd, aggregated_output="OUTPUT_ONLY")
        if fallback:
            event = {"type":"response_item","payload":{"type":"function_call","name":"exec_command",
                     "arguments":json.dumps({"cmd":cmd,"other":"OUTPUT_ONLY"})}}
        rows = extract([event], ID)["items"]
        self.assertNotIn("OUTPUT_ONLY", json.dumps(rows))
        self.assertNotIn("sensitive123", json.dumps(rows))
        return rows[0]

    def test_command_roundtrip(self):
        cmd = "printf '%s' 'hello world' | wc -c\ngit status --short"
        for row in [self.extract_command(["/bin/zsh","-lc",cmd]), self.extract_command(cmd,True)]:
            self.assertEqual(row["masked_command"],cmd)
        self.assertEqual(self.extract_command(["echo","hello world"])["masked_command"],"echo 'hello world'")

    def test_sensitive_positions(self):
        for cmd in [
            """curl -u me:sensitive123 -H 'Authorization: Bearer sensitive123' -H 'Cookie: a=sensitive123; b=2' https://example.com/items?key=sensitive123&limit=3""",
            """curl -d '{"password":"two sensitive123","size":12}' https://me:sensitive123@example.org""",
            "curl -H 'X-Api-Key: sensitive123' -b sensitive123 https://example.org",
            r'curl -d "{\"password\":\"sensitive123 value\"}" localhost',
            "curl -fsSu bob:sensitive123 localhost",
            "curl --user 'bob:abc'\\''sensitive123' localhost",
            "export MY_TOKEN='sensitive123 value'",
            "tool --password=/sensitive123/SKILL.md --token sensitive123",
            "echo '-----BEGIN PRIVATE KEY-----\nsensitive123\n-----END PRIVATE KEY-----'",
            "tool --api-key='sensitive123 value'",
            "curl https://example.org/hooks/sensitive123",
        ]:
            with self.subTest(cmd=cmd):
                value=self.extract_command(cmd+" && echo done")["masked_command"]
                self.assertIn("[REDACTED]",value)
                self.assertTrue(value.endswith("&& echo done"))

    def test_argv_and_headers(self):
        for cmd in [["curl","--user","x:ab'sensitive123"], ["tool","--password=hello sensitive123"], ["tool","--password","hello sensitive123"],
                    ["curl","-H","X-Auth: sensitive123","https://example.org"],
                    ["curl","-H","Authorization: Bearer sensitive123","-d","safe","https://example.org"],
                    ["sh","-c","curl --header 'X-API-Key: sensitive123' localhost:3281/graphql"]]:
            with self.subTest(cmd=cmd):
                self.assertIn("[REDACTED]",self.extract_command(cmd)["masked_command"])
        self.assertEqual(self.extract_command("git checkout -b feature")["masked_command"],"git checkout -b feature")

    def test_entropy_and_long_command(self):
        value="a6ZxsFRqlGa4JwxuVPe3JdD2oXrE1WGhjf"
        row=self.extract_command("echo '"+value+"'\n"+"echo a; "*500+"echo end")
        self.assertNotIn(value,row["masked_command"])
        self.assertTrue(row["masked_command"].endswith("echo end"))

    def test_detector_offline(self):
        token="AKIA"+"IOSFODNN7EXAMPLE"
        with patch("socket.socket.connect") as network:
            value=self.extract_command("echo "+token+" # pragma: allowlist secret")["masked_command"]
            network.assert_not_called()
        self.assertNotIn(token,value)
        self.assertIn("[REDACTED]",value)

    def test_scanner_error(self):
        with patch("detect_secrets.core.scan.scan_line", side_effect=RuntimeError("sensitive123")):
            row=self.extract_command("echo sensitive123")
        self.assertNotIn("masked_command",row)

    def test_invalid_fallback(self):
        for raw in ['{"cmd":"sensitive123"', '{"other":"sensitive123"}']:
            rows=extract([{"type":"response_item","payload":{"type":"function_call","name":"exec_command",
                          "arguments":raw}}],ID)["items"]
            self.assertNotIn("sensitive123",json.dumps(rows))
            self.assertNotIn("masked_command",rows[0])
