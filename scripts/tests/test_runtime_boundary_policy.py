import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
BOUNDARY_DOCUMENT = REPOSITORY_ROOT / "docs/17-cross-platform-runtime-boundary.md"
MOBILE_RUNTIME_DECISION = REPOSITORY_ROOT / "docs/18-mobile-runtime-benchmark.md"


class RuntimeBoundaryPolicyTest(unittest.TestCase):
    def test_runtime_boundary_contract_is_complete_and_discoverable(self) -> None:
        self.assertTrue(
            BOUNDARY_DOCUMENT.is_file(),
            "docs/17-cross-platform-runtime-boundary.md must define the canonical boundary",
        )
        contents = BOUNDARY_DOCUMENT.read_text(encoding="utf-8").lower()
        resource_model = (REPOSITORY_ROOT / "docs/05-resource-model.md").read_text(encoding="utf-8")

        self.assertIn("17-cross-platform-runtime-boundary.md", resource_model)
        for required_section in (
            "## ownership matrix",
            "## lifecycle and ownership",
            "## concurrency and async operations",
            "## cancellation",
            "## error contract",
            "## filesystem capabilities",
            "## transport boundary",
            "## normalized extraction contract",
            "## shutdown contract",
            "## mobile benchmark gate",
        ):
            with self.subTest(section=required_section):
                self.assertIn(required_section, contents)

        for required_owner in ("shared rust", "desktop", "ios", "android"):
            with self.subTest(owner=required_owner):
                self.assertIn(required_owner, contents)

        self.assertIn("must not duplicate business logic", contents)
        self.assertIn("typescript form api is deleted", contents)
        self.assertIn("hasura", contents)
        self.assertIn("tokio", contents)
        self.assertIn("axum", contents)

    def test_shared_form_core_has_no_platform_or_transport_dependencies(self) -> None:
        manifest = (
            REPOSITORY_ROOT / "runtime/rust/datapath-form-core/Cargo.toml"
        ).read_text(encoding="utf-8").lower()

        for forbidden_dependency in (
            "axum",
            "hasura",
            "tokio",
            "swift",
            "kotlin",
            "jni",
            "node",
        ):
            with self.subTest(dependency=forbidden_dependency):
                self.assertNotIn(forbidden_dependency, manifest)

    def test_mobile_runtime_decision_records_measured_gate_and_device_follow_up(self) -> None:
        self.assertTrue(
            MOBILE_RUNTIME_DECISION.is_file(),
            "docs/18-mobile-runtime-benchmark.md must record the benchmark decision",
        )
        contents = MOBILE_RUNTIME_DECISION.read_text(encoding="utf-8").lower()
        for required_text in (
            "direct rust bindings",
            "embedded hasura",
            "39,880,016",
            "physical device",
            "not yet measured",
            "release budgets",
            "runtime_benchmark",
        ):
            with self.subTest(required_text=required_text):
                self.assertIn(required_text, contents)


if __name__ == "__main__":
    unittest.main()
