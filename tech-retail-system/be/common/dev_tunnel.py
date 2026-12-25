"""HTTPS scheme adapter for an explicitly configured development tunnel only.

The Vite proxy strips forwarded identity headers and preserves HTTPS only for
the exact tunnel host. Both Vite and Django must listen on loopback.
"""

import re
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponseBadRequest

LOCAL_HTTPS_ORIGINS = ("https://localhost:5173", "https://127.0.0.1:5173")
LOCAL_STORE_ORIGINS = (*LOCAL_HTTPS_ORIGINS, "http://localhost:5173", "http://127.0.0.1:5173")


def storefront_urls(dev_origin, storefront, vnpay_return):
    """Keep the customer session origin and use a hostname for VNPay QR returns.

    The sandbox QR redirect drops the authority of literal loopback IP URLs.
    localhost survives that redirect; the read-only callback then redirects to
    the configured customer origin with an absolute URL.
    """
    if dev_origin not in LOCAL_HTTPS_ORIGINS or storefront.rstrip("/") not in LOCAL_STORE_ORIGINS:
        return storefront, vnpay_return
    # Never infer a payment destination from request headers or a public tunnel.
    # Preserve absent or invalid paths for the existing VNPay configuration checks.
    for origin in LOCAL_STORE_ORIGINS:
        if vnpay_return.startswith(origin + "/"):
            vnpay_return = "https://localhost:5173" + vnpay_return[len(origin) :]
            break
    return dev_origin, vnpay_return


def validate_origin(value, app_env):
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
        valid = app_env == "development" and (
            value in LOCAL_HTTPS_ORIGINS
            or (
                parsed.scheme == "https"
                and parsed.hostname
                and re.fullmatch(r"[a-z0-9]+(?:[.-][a-z0-9]+)*\.[a-z]{2,}", parsed.hostname)
                and value == f"https://{parsed.hostname}"
            )
        )
    except ValueError:
        valid = False
    if not valid:
        raise ImproperlyConfigured(
            "DEV_PUBLIC_ORIGIN requires development mode and an HTTPS origin without a path or port, or HTTPS localhost/127.0.0.1 on port 5173."
        )
    return value


class DevTunnelMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = settings.DEV_PUBLIC_ORIGIN
        tunneled = bool(origin and request.get_host() == urlsplit(origin).netloc)
        if tunneled:
            if (
                request.META.get("REMOTE_ADDR") not in ("127.0.0.1", "::1")
                or request.headers.get("X-Forwarded-Proto") != "https"
            ):
                return HttpResponseBadRequest("HTTPS tunnel required.")
            request.META["wsgi.url_scheme"] = "https"
        response = self.get_response(request)
        if tunneled:
            for name in (
                settings.SESSION_COOKIE_NAME,
                settings.CSRF_COOKIE_NAME,
                settings.SESSION_COOKIE_NAME + "_staff",
                settings.CSRF_COOKIE_NAME + "_staff",
            ):
                if name in response.cookies:
                    response.cookies[name]["secure"] = True
        return response
