import importlib.util
from pathlib import Path
import tempfile
import unittest

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "configure_facebook_https", ROOT / "scripts" / "configure_facebook_https.py"
)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class FacebookHttpsConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="facebook-https-config-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "be" / "config").mkdir(parents=True)
        (self.root / "be" / "config" / "settings.py").write_text("# fixture\n")
        (self.root / "fe").mkdir()
        (self.root / "be" / ".env").write_text(
            "APP_ENV=development\nFACEBOOK_APP_SECRET='fixture-only-secret'\n"
            "FACEBOOK_REDIRECT_URI=http://localhost:5173/api/v1/auth/facebook/callback/\n"
            "DB_PASSWORD='fixture-only-password'\n"
        )
        (self.root / "fe" / ".env.local").write_text("EXISTING_VALUE=keep-me\n")

    def test_update_rotation_and_disable_preserve_credentials_and_local_callback(self):
        backend = self.root / "be" / ".env"
        before = dotenv_values(backend)
        for origin in ("https://first.trycloudflare.com", "https://second.trycloudflare.com", ""):
            with self.subTest(origin=origin):
                result = helper.configure(self.root, origin)
                values = dotenv_values(backend)
                for name, value in before.items():
                    self.assertEqual(values[name], value)
                expected = [before["FACEBOOK_REDIRECT_URI"]]
                if origin:
                    expected.append(origin + helper.CALLBACK_PATH)
                self.assertEqual(values["FACEBOOK_REDIRECT_URIS"].split(","), expected)
                self.assertEqual(values["DEV_PUBLIC_ORIGIN"], origin)
                self.assertEqual(result, origin + helper.CALLBACK_PATH if origin else "")
                frontend = dotenv_values(self.root / "fe" / ".env.local")
                self.assertEqual(frontend["DEV_PUBLIC_ORIGIN"], origin)
                self.assertEqual(frontend["EXISTING_VALUE"], "keep-me")

    def test_invalid_origin_leaves_both_files_unchanged(self):
        files = [self.root / "be" / ".env", self.root / "fe" / ".env.local"]
        before = [path.read_bytes() for path in files]
        with self.assertRaises(Exception):
            helper.configure(self.root, "http://unsafe.example")
        self.assertEqual([path.read_bytes() for path in files], before)

    def test_local_https_requires_certificate_files_before_changing_config(self):
        backend = self.root / "be" / ".env"
        before = backend.read_bytes()
        for origin in ("https://localhost:5173", "https://127.0.0.1:5173"):
            with self.subTest(origin=origin), self.assertRaisesRegex(ValueError, "mkcert"):
                helper.configure(self.root, origin)
        self.assertEqual(backend.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
