import importlib.util
from pathlib import Path
import smtplib
import tempfile
import unittest
from unittest.mock import patch

from dotenv import dotenv_values

spec = importlib.util.spec_from_file_location(
    "configure_gmail", Path(__file__).resolve().parents[1] / "scripts/configure_gmail.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class GmailConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.env = Path(self.directory.name) / ".env"
        self.original = "EMAIL_DELIVERY_MODE=console\nDJANGO_SECRET_KEY=keep-this-value\nGEMINI_API_KEY=keep-ai-key\n"
        self.env.write_text(self.original, encoding="utf-8")

    @patch.object(module.smtplib, "SMTP")
    def test_verified_tls_then_atomic_config_preserves_unrelated_secrets(self, smtp):
        module.configure_gmail(" sender@gmail.com ", "abcd efgh ijkl mnop", self.env)
        client = smtp.return_value.__enter__.return_value
        smtp.assert_called_once_with("smtp.gmail.com", 587, timeout=15)
        self.assertTrue(client.starttls.call_args.kwargs["context"].check_hostname)
        client.login.assert_called_once_with("sender@gmail.com", "abcdefghijklmnop")
        client.sendmail.assert_not_called()
        client.send_message.assert_not_called()
        values = dotenv_values(self.env)
        self.assertEqual(values["EMAIL_DELIVERY_MODE"], "smtp")
        self.assertEqual(values["EMAIL_USE_TLS"], "true")
        self.assertEqual(values["EMAIL_USE_SSL"], "false")
        self.assertEqual(values["EMAIL_HOST_PASSWORD"], "abcdefghijklmnop")
        self.assertEqual(values["DEFAULT_FROM_EMAIL"], "Tech Retail <sender@gmail.com>")
        self.assertEqual(values["DJANGO_SECRET_KEY"], "keep-this-value")
        self.assertEqual(values["GEMINI_API_KEY"], "keep-ai-key")

    @patch.object(module.smtplib, "SMTP_SSL")
    @patch.object(module.smtplib, "SMTP")
    def test_disconnect_falls_back_to_verified_ssl_and_saves_matching_settings(
        self, smtp, smtp_ssl
    ):
        client = smtp.return_value.__enter__.return_value
        client.login.side_effect = smtplib.SMTPServerDisconnected("connection lost")
        stages = []
        port = module.configure_gmail(
            "sender@gmail.com",
            "abcdefghijklmnop",
            self.env,
            progress=lambda p, s: stages.append((p, s)),
        )
        self.assertEqual(port, 465)
        smtp.assert_called_once()
        smtp_ssl.assert_called_once()
        self.assertTrue(smtp_ssl.call_args.kwargs["context"].check_hostname)
        ssl_client = smtp_ssl.return_value.__enter__.return_value
        ssl_client.login.assert_called_once_with("sender@gmail.com", "abcdefghijklmnop")
        ssl_client.starttls.assert_not_called()
        ssl_client.sendmail.assert_not_called()
        values = dotenv_values(self.env)
        self.assertEqual(values["EMAIL_DELIVERY_MODE"], "smtp")
        self.assertEqual(values["EMAIL_PORT"], "465")
        self.assertEqual(values["EMAIL_USE_TLS"], "false")
        self.assertEqual(values["EMAIL_USE_SSL"], "true")
        self.assertIn((465, "authenticate"), stages)

    @patch.object(module.smtplib, "SMTP_SSL")
    @patch.object(module.smtplib, "SMTP")
    def test_persistent_disconnect_keeps_original_configuration(self, smtp, smtp_ssl):
        smtp.return_value.__enter__.return_value.login.side_effect = smtplib.SMTPServerDisconnected(
            "connection lost"
        )
        smtp_ssl.return_value.__enter__.return_value.login.side_effect = (
            smtplib.SMTPServerDisconnected("connection lost")
        )
        with self.assertRaises(smtplib.SMTPServerDisconnected) as caught:
            module.configure_gmail("sender@gmail.com", "abcdefghijklmnop", self.env)
        smtp.assert_called_once()
        smtp_ssl.assert_called_once()
        self.assertEqual(caught.exception.smtp_stage, "authenticate")
        self.assertEqual(caught.exception.smtp_port, 465)
        self.assertEqual(self.env.read_text(encoding="utf-8"), self.original)

    @patch.object(module.smtplib, "SMTP_SSL")
    @patch.object(module.smtplib, "SMTP")
    def test_auth_failure_does_not_enable_smtp_or_change_env(self, smtp, smtp_ssl):
        smtp.return_value.__enter__.return_value.login.side_effect = (
            smtplib.SMTPAuthenticationError(535, b"invalid")
        )
        with self.assertRaises(smtplib.SMTPAuthenticationError):
            module.configure_gmail("sender@gmail.com", "abcdefghijklmnop", self.env)
        self.assertEqual(self.env.read_text(encoding="utf-8"), self.original)
        smtp.assert_called_once()
        smtp_ssl.assert_not_called()

    @patch.object(module.smtplib, "SMTP")
    def test_failed_file_update_preserves_original(self, smtp):
        with patch.object(module, "set_key", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                module.configure_gmail("sender@gmail.com", "abcdefghijklmnop", self.env)
        self.assertEqual(self.env.read_text(encoding="utf-8"), self.original)
        self.assertEqual(list(self.env.parent.glob(".env.gmail-*")), [])

    @patch.object(module.smtplib, "SMTP")
    def test_header_injection_and_empty_password_rejected_before_connect(self, smtp):
        for email, password in [
            ("sender@gmail.com\r\nBcc:x@y.com", "secret"),
            ("sender@gmail.com", " "),
            ("sender@gmail.com", "normal-password"),
            ("sender@gmail.com", "abcd\tefghijklmnop"),
        ]:
            with self.assertRaises(ValueError):
                module.configure_gmail(email, password, self.env)
        smtp.assert_not_called()


if __name__ == "__main__":
    unittest.main()
