from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from common.dev_tunnel import DevTunnelMiddleware, storefront_urls, validate_origin

ORIGIN = "https://demo.trycloudflare.com"


@override_settings(DEV_PUBLIC_ORIGIN=ORIGIN, ALLOWED_HOSTS=["localhost", "demo.trycloudflare.com"])
class DevTunnelTests(SimpleTestCase):
    def test_storefront_only_upgrades_local_vite_urls(self):
        local = "http://localhost:5173"
        path = "/api/v1/payments/vnpay/return/"
        for origin in ("https://127.0.0.1:5173", "https://localhost:5173"):
            self.assertEqual(
                storefront_urls(origin, local, local + path),
                (origin, "https://localhost:5173" + path),
            )
            self.assertEqual(
                storefront_urls(origin, origin, origin + path),
                (origin, "https://localhost:5173" + path),
            )
            for url in ("", ORIGIN + path, "http://localhost:8000" + path, local + ".evil/"):
                self.assertEqual(storefront_urls(origin, local, url), (origin, url))
            self.assertEqual(
                storefront_urls(origin, ORIGIN, ORIGIN + path), (ORIGIN, ORIGIN + path)
            )
        for origin in ("", ORIGIN):
            self.assertEqual(storefront_urls(origin, local, local + path), (local, local + path))

    def test_origin_validation(self):
        self.assertEqual(validate_origin("", "production"), "")
        self.assertEqual(validate_origin(ORIGIN, "development"), ORIGIN)
        self.assertEqual(
            validate_origin("https://localhost:5173", "development"), "https://localhost:5173"
        )
        self.assertEqual(
            validate_origin("https://127.0.0.1:5173", "development"), "https://127.0.0.1:5173"
        )
        for value in (
            "http://demo.example",
            "https://localhost",
            "https://127.0.0.1",
            "https://127.0.0.1:5174",
            "http://127.0.0.1:5173",
            "https://user:secret@demo.example",
            ORIGIN + "/",
            ORIGIN + ":443",
            ORIGIN + ":5173",
            ORIGIN + "/path",
            ORIGIN + "?x=1",
            ORIGIN + "#x",
            ORIGIN + "\\evil",
            ORIGIN + "\n",
        ):
            with self.subTest(value=value), self.assertRaises(ImproperlyConfigured):
                validate_origin(value, "development")
        with self.assertRaises(ImproperlyConfigured):
            validate_origin(ORIGIN, "production")

    def response_for(self, host, peer="127.0.0.1", proto="https"):
        request = RequestFactory().get(
            "/api/v1/auth/facebook/start/",
            HTTP_HOST=host,
            REMOTE_ADDR=peer,
            HTTP_X_FORWARDED_PROTO=proto,
        )

        def view(request):
            response = HttpResponse(request.build_absolute_uri("/api/v1/auth/facebook/callback/"))
            response.set_cookie("sessionid", "example", httponly=True, samesite="Lax")
            response.set_cookie("csrftoken", "example")
            return response

        return DevTunnelMiddleware(view)(request)

    def test_verified_tunnel_builds_https_callback_and_secure_cookies(self):
        response = self.response_for("demo.trycloudflare.com")
        self.assertEqual(response.content.decode(), ORIGIN + "/api/v1/auth/facebook/callback/")
        self.assertTrue(response.cookies["sessionid"]["secure"])
        self.assertTrue(response.cookies["csrftoken"]["secure"])
        self.assertTrue(response.cookies["sessionid"]["httponly"])
        self.assertEqual(response.cookies["sessionid"]["samesite"], "Lax")

    def test_external_peer_or_wrong_scheme_cannot_claim_https(self):
        for peer, proto in [
            ("192.0.2.1", "https"),
            ("127.0.0.1", "http"),
            ("127.0.0.1", "https,http"),
        ]:
            with self.subTest(peer=peer, proto=proto):
                self.assertEqual(
                    self.response_for("demo.trycloudflare.com", peer, proto).status_code, 400
                )

    def test_forwarded_scheme_never_changes_loopback_login(self):
        response = self.response_for("localhost:5173")
        self.assertTrue(response.content.decode().startswith("http://localhost:5173/"))
        self.assertFalse(response.cookies["sessionid"]["secure"])

    @override_settings(DEV_PUBLIC_ORIGIN="https://localhost:5173")
    def test_explicit_local_https_uses_https_callback_and_secure_cookies(self):
        response = self.response_for("localhost:5173")
        self.assertEqual(
            response.content.decode(), "https://localhost:5173/api/v1/auth/facebook/callback/"
        )
        self.assertTrue(response.cookies["sessionid"]["secure"])
        self.assertEqual(self.response_for("localhost:5173", proto="http").status_code, 400)

    @override_settings(
        DEV_PUBLIC_ORIGIN="https://127.0.0.1:5173", ALLOWED_HOSTS=["localhost", "127.0.0.1"]
    )
    def test_ip_https_keeps_ip_and_port_and_does_not_switch_to_localhost(self):
        response = self.response_for("127.0.0.1:5173")
        self.assertEqual(
            response.content.decode(), "https://127.0.0.1:5173/api/v1/auth/facebook/callback/"
        )
        self.assertTrue(response.cookies["sessionid"]["secure"])
        self.assertEqual(self.response_for("127.0.0.1:5173", proto="http").status_code, 400)
        other = self.response_for("localhost:5173")
        self.assertTrue(other.content.decode().startswith("http://localhost:5173/"))
