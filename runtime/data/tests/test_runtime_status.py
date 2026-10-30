import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import URLError


MANAGE_PATH = Path(__file__).resolve().parents[1] / "scripts/manage.py"
SPEC = importlib.util.spec_from_file_location("datapath_runtime_manage", MANAGE_PATH)
manage = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = manage
SPEC.loader.exec_module(manage)


def compose_observation(*, available=True, services=None, diagnostic=None):
    return {
        "available": available,
        "services": services or [],
        "diagnostic": diagnostic,
    }


def gateway_observation(*, reachable, healthy, diagnostic=None):
    return {
        "reachable": reachable,
        "healthy": healthy,
        "diagnostic": diagnostic,
    }


def healthy_services():
    return [
        {"service": service, "state": "running", "health": "healthy"}
        for service in manage.EXPECTED_RUNTIME_SERVICES
    ]


class RuntimeStatusTest(unittest.TestCase):
    def test_compose_observation_accepts_ndjson_from_multiple_services(self):
        result = MagicMock()
        result.returncode = 0
        result.stderr = ""
        result.stdout = "\n".join(
            json.dumps({
                "Service": service,
                "State": "running",
                "Health": "healthy" if service != "engine" else "",
            })
            for service in manage.EXPECTED_RUNTIME_SERVICES
        )
        with patch.object(manage.subprocess, "run", return_value=result):
            observation = manage.observe_compose(["docker", "compose"], {})

        self.assertTrue(observation["available"])
        self.assertEqual(
            [service["service"] for service in observation["services"]],
            manage.EXPECTED_RUNTIME_SERVICES,
        )

    def test_healthy_gateway_and_expected_services_are_running(self):
        report = manage.classify_runtime_status(
            "local",
            "http://127.0.0.1:3281",
            compose_observation(services=healthy_services()),
            gateway_observation(reachable=True, healthy=True),
        )

        self.assertEqual(report["state"], "running")
        self.assertEqual(report["recommended_action"], "none")
        self.assertEqual(manage.status_exit_code(report), 0)

    def test_reachable_gateway_with_denied_docker_access_is_degraded_not_stopped(self):
        report = manage.classify_runtime_status(
            "local",
            "http://127.0.0.1:3281",
            compose_observation(available=False, diagnostic="permission denied"),
            gateway_observation(reachable=True, healthy=True),
        )

        self.assertEqual(report["state"], "degraded")
        self.assertNotEqual(report["recommended_action"], "start")
        self.assertIn("permission denied", " ".join(report["diagnostics"]))

    def test_reachable_gateway_with_empty_compose_project_is_degraded_not_stopped(self):
        report = manage.classify_runtime_status(
            "local",
            "http://127.0.0.1:3281",
            compose_observation(),
            gateway_observation(reachable=True, healthy=True),
        )

        self.assertEqual(report["state"], "degraded")
        self.assertNotEqual(report["recommended_action"], "start")

    def test_absent_services_and_refused_gateway_are_stopped(self):
        report = manage.classify_runtime_status(
            "local",
            "http://127.0.0.1:3281",
            compose_observation(),
            gateway_observation(reachable=False, healthy=False, diagnostic="connection refused"),
        )

        self.assertEqual(report["state"], "stopped")
        self.assertEqual(report["recommended_action"], "start")
        self.assertNotEqual(manage.status_exit_code(report), 0)

    def test_unhealthy_containers_with_responding_gateway_are_degraded(self):
        services = healthy_services()
        services[0] = {"service": services[0]["service"], "state": "running", "health": "unhealthy"}
        report = manage.classify_runtime_status(
            "local",
            "http://127.0.0.1:3281",
            compose_observation(services=services),
            gateway_observation(reachable=True, healthy=False, diagnostic="GraphQL health check failed"),
        )

        self.assertEqual(report["state"], "degraded")
        self.assertEqual(report["recommended_action"], "investigate")

    def test_timeout_with_unavailable_docker_is_unknown(self):
        report = manage.classify_runtime_status(
            "local",
            "http://127.0.0.1:3281",
            compose_observation(available=False, diagnostic="permission denied"),
            gateway_observation(reachable=None, healthy=None, diagnostic="health check timed out"),
        )

        self.assertEqual(report["state"], "unknown")
        self.assertNotEqual(report["recommended_action"], "start")

    def test_non_default_port_is_used_by_gateway_probe(self):
        response = unittest.mock.MagicMock()
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        response.read.return_value = b'{"data":{"__typename":"Query"}}'
        with patch.object(manage, "urlopen", return_value=response) as urlopen:
            observation = manage.probe_gateway("http://127.0.0.1:4328")

        self.assertTrue(observation["healthy"])
        self.assertEqual(urlopen.call_args.args[0].full_url, "http://127.0.0.1:4328/graphql")

    def test_malformed_gateway_response_is_reachable_but_unhealthy(self):
        response = unittest.mock.MagicMock()
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        response.read.return_value = b"not json"
        with patch.object(manage, "urlopen", return_value=response):
            observation = manage.probe_gateway("http://127.0.0.1:3281")

        self.assertTrue(observation["reachable"])
        self.assertFalse(observation["healthy"])
        self.assertIn("invalid JSON", observation["diagnostic"])

    def test_connection_refusal_is_distinct_from_timeout(self):
        with patch.object(manage, "urlopen", side_effect=URLError("connection refused")):
            refused = manage.probe_gateway("http://127.0.0.1:3281")
        with patch.object(manage, "urlopen", side_effect=TimeoutError("timed out")):
            timed_out = manage.probe_gateway("http://127.0.0.1:3281")

        self.assertFalse(refused["reachable"])
        self.assertIsNone(timed_out["reachable"])

    def test_json_contract_has_stable_automation_fields(self):
        report = manage.classify_runtime_status(
            "development",
            "http://127.0.0.1:4567",
            compose_observation(services=healthy_services()),
            gateway_observation(reachable=True, healthy=True),
        )
        serialized = json.loads(json.dumps(report))

        self.assertEqual(
            set(serialized),
            {
                "instance",
                "state",
                "endpoint",
                "endpoint_reachable",
                "endpoint_healthy",
                "services",
                "docker_available",
                "diagnostics",
                "recommended_action",
            },
        )


if __name__ == "__main__":
    unittest.main()
