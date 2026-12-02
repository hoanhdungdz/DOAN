from io import BytesIO
from types import SimpleNamespace

from PIL import Image
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.accounts.avatar import sanitize_avatar
from apps.accounts.google_login import account_for
from apps.accounts.models import User, UserAvatar
from rest_framework.exceptions import ValidationError


def photo(fmt="PNG", color="green"):
    out = BytesIO()
    Image.new("RGB", (90, 140), color).save(out, fmt)
    return SimpleUploadedFile(
        "portrait." + fmt.lower(), out.getvalue(), content_type="image/" + fmt.lower()
    )


@override_settings(CSRF_TRUSTED_ORIGINS=["http://localhost:5173", "http://localhost:5174"])
class AvatarTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a = User.objects.create_user("avatar-a@test.invalid", "Test-password-2026!")
        cls.b = User.objects.create_superuser("avatar-b@test.invalid", "Test-password-2026!")

    def setUp(self):
        cache.clear()
        self.client = APIClient(enforce_csrf_checks=True)

    def token(self, host="localhost:5173"):
        return self.client.get("/api/v1/auth/csrf/", HTTP_HOST=host).json()["csrfToken"]

    def login(self, user, host="localhost:5173"):
        result = self.client.post(
            "/api/v1/auth/login/",
            {"email": user.email, "password": "Test-password-2026!"},
            format="json",
            HTTP_HOST=host,
            HTTP_X_CSRFTOKEN=self.token(host),
        )
        self.assertEqual(result.status_code, 200, result.content)
        return result.json()["user"]

    def upload(self, image=None, host="localhost:5173", **extra):
        return self.client.post(
            "/api/v1/auth/avatar/",
            {"image": image or photo(), **extra},
            format="multipart",
            HTTP_HOST=host,
            HTTP_X_CSRFTOKEN=self.token(host),
        )

    def test_anonymous_cannot_read_upload_or_delete(self):
        self.assertEqual(self.client.get("/api/v1/auth/avatar/").status_code, 403)
        self.assertEqual(self.upload().status_code, 403)
        self.assertEqual(
            self.client.delete("/api/v1/auth/avatar/", HTTP_X_CSRFTOKEN=self.token()).status_code,
            403,
        )
        self.assertFalse(UserAvatar.objects.exists())

    def test_upload_reencodes_image_and_versions_replacements(self):
        user = self.login(self.a)
        self.assertIsNone(user["avatar_version"])
        self.assertTrue(user["has_password"])
        result = self.upload()
        self.assertEqual(result.status_code, 200, result.content)
        first = result.json()["user"]["avatar_version"]
        response = self.client.get("/api/v1/auth/avatar/", HTTP_HOST="localhost:5173")
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        with Image.open(BytesIO(response.content)) as image:
            self.assertEqual(image.size, (512, 512))
            self.assertFalse(image.getexif())
        self.assertNotEqual(
            self.upload(photo("WEBP", "blue")).json()["user"]["avatar_version"], first
        )
        self.assertEqual(UserAvatar.objects.count(), 1)

    def test_invalid_or_oversize_upload_keeps_existing_image(self):
        self.login(self.a)
        self.upload()
        original = bytes(UserAvatar.objects.get(user=self.a).content)
        for upload in [
            SimpleUploadedFile("fake.png", b"<svg>bad</svg>", content_type="image/png"),
            SimpleUploadedFile(
                "large.jpg", b"a" * (5 * 1024 * 1024 + 1), content_type="image/jpeg"
            ),
            photo("GIF"),
        ]:
            self.assertEqual(self.upload(upload).status_code, 400)
            self.assertEqual(bytes(UserAvatar.objects.get(user=self.a).content), original)

    def test_pixel_limit_and_metadata_are_enforced(self):
        with self.assertRaises(ValidationError):
            out = BytesIO()
            Image.new("RGB", (4001, 4000)).save(out, "PNG")
            sanitize_avatar(SimpleUploadedFile("huge.png", out.getvalue()))
        out = BytesIO()
        image = Image.new("RGB", (10, 10))
        exif = Image.Exif()
        exif[270] = "private metadata"
        image.save(out, "JPEG", exif=exif)
        cleaned = sanitize_avatar(SimpleUploadedFile("meta.jpg", out.getvalue()))
        self.assertNotIn(b"private metadata", cleaned)

    def test_customer_and_admin_avatars_are_independent_in_one_cookie_jar(self):
        self.login(self.a)
        a_version = self.upload().json()["user"]["avatar_version"]
        self.login(self.b, "localhost:5174")
        self.assertEqual(
            self.client.get("/api/v1/auth/avatar/", HTTP_HOST="localhost:5174").status_code, 404
        )
        self.upload(photo(color="blue"), host="localhost:5174", user=self.a.pk)
        self.assertEqual(UserAvatar.objects.count(), 2)
        for host, user in [("localhost:5173", self.a), ("localhost:5174", self.b)]:
            response = self.client.get("/api/v1/auth/avatar/", HTTP_HOST=host)
            self.assertEqual(response.content, bytes(UserAvatar.objects.get(user=user).content))
        response = self.client.delete(
            "/api/v1/auth/avatar/",
            HTTP_HOST="localhost:5174",
            HTTP_X_CSRFTOKEN=self.token("localhost:5174"),
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["user"]["avatar_version"])
        self.assertEqual(str(UserAvatar.objects.get(user=self.a).version), a_version)

    def test_upload_delete_require_correct_portal_csrf(self):
        self.login(self.a)
        self.login(self.b, "localhost:5174")
        for method in ("post", "delete"):
            response = getattr(self.client, method)(
                "/api/v1/auth/avatar/",
                {"image": photo()} if method == "post" else {},
                format="multipart",
                HTTP_HOST="localhost:5174",
                HTTP_X_CSRFTOKEN=self.token("localhost:5173"),
            )
            self.assertEqual(response.status_code, 403)
        self.assertFalse(UserAvatar.objects.exists())

    def test_delete_is_idempotent_and_logout_relogin_retains_upload(self):
        self.login(self.a)
        first = self.upload().json()["user"]["avatar_version"]
        self.client.post(
            "/api/v1/auth/logout/", {}, HTTP_HOST="localhost:5173", HTTP_X_CSRFTOKEN=self.token()
        )
        self.assertEqual(
            self.client.get("/api/v1/auth/avatar/", HTTP_HOST="localhost:5173").status_code, 403
        )
        self.assertEqual(self.login(self.a)["avatar_version"], first)
        for _ in range(2):
            self.assertEqual(
                self.client.delete(
                    "/api/v1/auth/avatar/",
                    HTTP_HOST="localhost:5173",
                    HTTP_X_CSRFTOKEN=self.token(),
                ).status_code,
                200,
            )
        self.assertEqual(
            self.client.get("/api/v1/auth/avatar/", HTTP_HOST="localhost:5173").status_code, 404
        )

    def test_google_and_facebook_link_and_login_keep_uploaded_avatar(self):
        self.login(self.a)
        self.upload()
        original = UserAvatar.objects.get(user=self.a)
        for provider in ("google", "facebook"):
            claims = {
                "sub": provider + "-subject",
                "email": self.a.email,
                "name": "Provider name",
                "picture": "https://example.invalid/other.jpg",
            }
            self.assertEqual(
                account_for(
                    claims, SimpleNamespace(link_account=True, user_id=self.a.pk), provider
                ).pk,
                self.a.pk,
            )
            self.assertEqual(
                account_for(claims, SimpleNamespace(link_account=False), provider).pk, self.a.pk
            )
            current = UserAvatar.objects.get(user=self.a)
            self.assertEqual(current.version, original.version)
            self.assertEqual(current.content, original.content)

    def test_passwordless_account_uses_existing_email_verification_flow(self):
        social = User.objects.create_user("social-avatar@test.invalid", None)
        self.client.force_authenticate(user=social)
        self.assertFalse(self.client.get("/api/v1/auth/me/").json()["user"]["has_password"])
        result = self.client.post(
            "/api/v1/auth/change-password/",
            {"current_password": "", "password": "New-safe-password-2026!"},
            format="json",
        )
        self.assertEqual(result.status_code, 400)
        social.refresh_from_db()
        self.assertFalse(social.has_usable_password())
