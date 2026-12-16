import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
GUIDE = REPOSITORY_ROOT / "docs/21-append-only-field-journals.md"
FORM_API = REPOSITORY_ROOT / "docs/16-form-api.md"
RESOURCE_MODEL = REPOSITORY_ROOT / "docs/05-resource-model.md"


class FieldJournalDocumentationTest(unittest.TestCase):
    def test_optional_field_journal_guide_is_complete_and_discoverable(self) -> None:
        self.assertTrue(GUIDE.is_file(), "Add the append-only field journal guide")
        guide = GUIDE.read_text(encoding="utf-8").lower()

        for required_text in (
            "optional modeling convention",
            "not enforced by the form api",
            "container_uuid",
            "record_uuid",
            "field",
            "value",
            "task tracker",
            "extracted table",
            "deleted",
            "current-state projection",
            "historical projection",
            "first-seen order",
            "json array",
            "/api/forms",
            "alternative schemas",
        ):
            with self.subTest(required_text=required_text):
                self.assertIn(required_text, guide)

        self.assertIn("21-append-only-field-journals.md", FORM_API.read_text())
        self.assertIn("21-append-only-field-journals.md", RESOURCE_MODEL.read_text())


if __name__ == "__main__":
    unittest.main()
