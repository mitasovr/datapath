import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
BINDING_DOCUMENT = REPOSITORY_ROOT / "docs/19-mobile-bindings.md"


class MobileBindingPolicyTest(unittest.TestCase):
    def test_mobile_binding_contract_is_portable_and_complete(self) -> None:
        self.assertTrue(
            BINDING_DOCUMENT.is_file(),
            "docs/19-mobile-bindings.md must define the portable mobile binding contract",
        )
        contents = BINDING_DOCUMENT.read_text(encoding="utf-8").lower()
        for required_text in (
            "abi version",
            "direct rust bindings",
            "swift",
            "kotlin",
            "jni",
            "uniffi",
            "ownership",
            "cancellation",
            "progress",
            "structured error",
            "storage root",
            "business logic",
            "android implementation begins",
        ):
            with self.subTest(required_text=required_text):
                self.assertIn(required_text, contents)

        boundary = (
            REPOSITORY_ROOT / "docs/17-cross-platform-runtime-boundary.md"
        ).read_text(encoding="utf-8")
        self.assertIn("19-mobile-bindings.md", boundary)


if __name__ == "__main__":
    unittest.main()
