import json
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


class FormApiCutoverTest(unittest.TestCase):
    def test_runtime_uses_only_the_rust_form_api(self) -> None:
        typescript_package = REPOSITORY_ROOT / "runtime/frontend/apps/form-api"
        self.assertFalse(
            typescript_package.exists() and any(typescript_package.rglob("*")),
            "the TypeScript Form API package must be deleted after cutover",
        )

        frontend_package = json.loads(
            (REPOSITORY_ROOT / "runtime/frontend/package.json").read_text(encoding="utf-8")
        )
        for script in ("build", "typecheck"):
            self.assertNotIn("@datapath/form-api", frontend_package["scripts"][script])

        lockfile = (REPOSITORY_ROOT / "runtime/frontend/pnpm-lock.yaml").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("apps/form-api:", lockfile)

        compose = (REPOSITORY_ROOT / "runtime/data/compose.yaml").read_text(
            encoding="utf-8"
        )
        self.assertIn("dockerfile: runtime/rust/form-api.Dockerfile", compose)
        self.assertNotIn("runtime/frontend/apps/form-api/Dockerfile", compose)

        dockerfile = REPOSITORY_ROOT / "runtime/rust/form-api.Dockerfile"
        self.assertTrue(dockerfile.is_file())
        dockerfile_contents = dockerfile.read_text(encoding="utf-8")
        self.assertIn("datapath-form-api", dockerfile_contents)
        self.assertNotIn("node", dockerfile_contents.lower())


if __name__ == "__main__":
    unittest.main()
