"""Check destructive test-database configuration guards without connecting to MySQL."""

import os
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DatabaseSettingsTests(unittest.TestCase):
    def load_settings(self, test_name, app_name="tech_retail"):
        env = {
            **os.environ,
            "DB_NAME": app_name,
            "DB_TEST_NAME": test_name,
            "DJANGO_SECRET_KEY": "database-configuration-test-only",
            "APP_ENV": "development",
            "GOOGLE_LOGIN_ENABLED": "false",
            "FACEBOOK_LOGIN_ENABLED": "false",
            "GEMINI_ENABLED": "false",
            "VNPAY_SANDBOX_ENABLED": "false",
        }
        return subprocess.run(
            [
                sys.executable,
                "-c",
                "from config.settings import DATABASES; "
                "d = DATABASES['default']; print(d['NAME'], d['TEST']['NAME'])",
            ],
            cwd=ROOT / "be",
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )

    def test_default_keeps_django_test_prefix(self):
        result = self.load_settings("")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "tech_retail test_tech_retail")

    def test_explicit_test_database_preserves_application_database(self):
        result = self.load_settings("tech0retail")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "tech_retail tech0retail")

    def test_same_database_is_rejected_including_case_and_whitespace(self):
        for name in ("tech_retail", "TECH_RETAIL", " tech_retail "):
            with self.subTest(name=name):
                result = self.load_settings(name)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("DB_TEST_NAME must differ from DB_NAME", result.stderr)

    def test_collision_guard_uses_configured_application_name(self):
        result = self.load_settings("MY_APP", app_name="my_app")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DB_TEST_NAME must differ from DB_NAME", result.stderr)

    def test_invalid_or_overlong_identifiers_are_rejected(self):
        for name in ("test`db", "test/db", "x" * 65):
            with self.subTest(name=name):
                result = self.load_settings(name)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("DB_TEST_NAME must contain", result.stderr)


if __name__ == "__main__":
    unittest.main()
