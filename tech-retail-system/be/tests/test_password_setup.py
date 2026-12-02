from datetime import timedelta
from types import SimpleNamespace

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User, UserAvatar
from apps.accounts.passwords import PROOF_KEY, mark_oauth_verified
from apps.accounts.google_login import safe_next


@override_settings(CSRF_TRUSTED_ORIGINS=["http://localhost:5173", "http://localhost:5174"])
class PasswordSetupTests(TestCase):
    def test_password_setup_return_path_is_allowlisted_without_open_redirects(self):
        self.assertEqual(safe_next("/profile/change-password"), "/profile/change-password")
        for path in [
            "//example.invalid/profile/change-password",
            "https://example.invalid/profile/change-password",
            "/profile/change-password/extra",
        ]:
            self.assertEqual(safe_next(path), "")

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("passwordless@test.invalid", None)
        self.client = APIClient(enforce_csrf_checks=True)

    def csrf(self):
        return self.client.get("/api/v1/auth/csrf/", HTTP_HOST="localhost:5173").json()["csrfToken"]

    def verified(self):
        self.client.force_login(self.user)
        session = self.client.session
        mark_oauth_verified(SimpleNamespace(session=session), self.user)
        session.save()

    def set_password(self, password="New-safe-password-2026!", **headers):
        return self.client.post(
            "/api/v1/auth/set-password/",
            {"password": password},
            format="json",
            HTTP_HOST="localhost:5173",
            **headers,
        )

    def test_anonymous_and_unverified_sessions_cannot_set_password(self):
        self.assertEqual(self.set_password(HTTP_X_CSRFTOKEN=self.csrf()).status_code, 403)
        self.client.force_login(self.user)
        result = self.set_password(HTTP_X_CSRFTOKEN=self.csrf())
        self.assertEqual(result.status_code, 403)
        self.assertEqual(result.json()["code"], "OAUTH_REAUTH_REQUIRED")
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_usable_password())

    def test_expired_future_or_other_account_proof_cannot_set_password(self):
        self.client.force_login(self.user)
        for proof in [
            {"user": self.user.pk, "at": (timezone.now() - timedelta(minutes=6)).timestamp()},
            {"user": self.user.pk + 1, "at": timezone.now().timestamp()},
            {"user": self.user.pk, "at": (timezone.now() + timedelta(minutes=1)).timestamp()},
        ]:
            session = self.client.session
            session[PROOF_KEY] = proof
            session.save()
            self.assertEqual(self.set_password(HTTP_X_CSRFTOKEN=self.csrf()).status_code, 403)

    def test_verified_setup_requires_csrf_and_is_not_shared_with_another_portal(self):
        self.verified()
        self.assertEqual(self.set_password().status_code, 403)
        self.assertIsNone(
            self.client.get("/api/v1/auth/me/", HTTP_HOST="localhost:5174").json()["user"]
        )
        self.assertTrue(
            self.client.get("/api/v1/auth/me/", HTTP_HOST="localhost:5173").json()["user"][
                "can_set_password"
            ]
        )

    def test_weak_or_non_string_password_does_not_consume_valid_proof(self):
        self.verified()
        for password in ["123", None, {"password": "invalid"}]:
            self.assertEqual(
                self.set_password(password, HTTP_X_CSRFTOKEN=self.csrf()).status_code, 400
            )
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_usable_password())
        self.assertIn(PROOF_KEY, self.client.session)

    def test_first_password_retains_avatar_logs_out_and_cannot_be_replayed(self):
        UserAvatar.objects.create(user=self.user, content=b"test-image")
        self.verified()
        other = APIClient()
        other.force_login(self.user)
        old_session = self.client.session.session_key
        response = self.set_password(HTTP_X_CSRFTOKEN=self.csrf())
        self.assertEqual(response.status_code, 200, response.content)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("New-safe-password-2026!"))
        self.assertEqual(UserAvatar.objects.get(user=self.user).content, b"test-image")
        self.assertIsNone(
            self.client.get("/api/v1/auth/me/", HTTP_HOST="localhost:5173").json()["user"]
        )
        self.assertIsNone(other.get("/api/v1/auth/me/", HTTP_HOST="localhost:5173").json()["user"])
        self.assertNotIn(PROOF_KEY, self.client.session)
        self.client.cookies["sessionid"] = old_session
        self.assertEqual(self.set_password(HTTP_X_CSRFTOKEN=self.csrf()).status_code, 403)

    def test_existing_password_cannot_be_overwritten_by_setup_or_empty_current_password(self):
        self.user.set_password("Existing-safe-password!")
        self.user.save()
        self.client.force_login(self.user)
        session = self.client.session
        session[PROOF_KEY] = {"user": self.user.pk, "at": timezone.now().timestamp()}
        session.save()
        self.assertEqual(self.set_password(HTTP_X_CSRFTOKEN=self.csrf()).status_code, 403)
        response = self.client.post(
            "/api/v1/auth/change-password/",
            {"current_password": "", "password": "New-safe-password-2026!"},
            format="json",
            HTTP_HOST="localhost:5173",
            HTTP_X_CSRFTOKEN=self.csrf(),
        )
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Existing-safe-password!"))

    def test_change_password_requires_correct_old_password_then_logs_out(self):
        self.user.set_password("Existing-safe-password!")
        self.user.save()
        self.client.force_login(self.user)
        for old, expected in [("wrong-old-password", 400), ("Existing-safe-password!", 200)]:
            response = self.client.post(
                "/api/v1/auth/change-password/",
                {"current_password": old, "password": "New-safe-password-2026!"},
                format="json",
                HTTP_HOST="localhost:5173",
                HTTP_X_CSRFTOKEN=self.csrf(),
            )
            self.assertEqual(response.status_code, expected, response.content)
            if expected == 400:
                self.user.refresh_from_db()
                self.assertTrue(self.user.check_password("Existing-safe-password!"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("New-safe-password-2026!"))
        self.assertIsNone(
            self.client.get("/api/v1/auth/me/", HTTP_HOST="localhost:5173").json()["user"]
        )
