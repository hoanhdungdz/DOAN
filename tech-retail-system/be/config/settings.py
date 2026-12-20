import os
import re
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv
from common.dev_tunnel import storefront_urls, validate_origin

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def flag(name, default=False):
    return os.getenv(name, str(default)).lower() == "true"


def csv(name, default):
    return [x.strip() for x in os.getenv(name, default).split(",") if x.strip()]


APP_ENV = os.getenv("APP_ENV", "development")
DEV_PUBLIC_ORIGIN = validate_origin(os.getenv("DEV_PUBLIC_ORIGIN", ""), APP_ENV)
# A public development tunnel must never expose Django's debug pages.
DEBUG = flag("DJANGO_DEBUG", True) and not DEV_PUBLIC_ORIGIN
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if not SECRET_KEY or SECRET_KEY.startswith("CHANGE_ME"):
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY in be/.env (do not commit secrets).")
ALLOWED_HOSTS = csv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver")
if DEV_PUBLIC_ORIGIN:
    ALLOWED_HOSTS.append(DEV_PUBLIC_ORIGIN.removeprefix("https://").split(":")[0])
MODULES = [
    "accounts",
    "products",
    "stores",
    "inventory",
    "customers",
    "orders",
    "payments",
    "suppliers",
    "reports",
    "ai_consultation",
]
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "corsheaders",
    "drf_spectacular",
    "common",
    *["apps." + x for x in MODULES],
]
MIDDLEWARE = [
    "common.dev_tunnel.DevTunnelMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "common.portal_sessions.PortalCookieMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "common.middleware.RequestContextMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]
WSGI_APPLICATION = "config.wsgi.application"
DB_NAME = os.getenv("DB_NAME", "tech_retail")
DB_TEST_NAME = os.getenv("DB_TEST_NAME", "").strip() or f"test_{DB_NAME}"
if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", DB_TEST_NAME):
    raise ImproperlyConfigured(
        "DB_TEST_NAME must contain 1-64 ASCII letters, digits or underscores."
    )
# MySQL on Windows compares database names without case sensitivity.
if DB_TEST_NAME.casefold() == DB_NAME.casefold():
    raise ImproperlyConfigured(
        "DB_TEST_NAME must differ from DB_NAME; tests destroy their database."
    )
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": DB_NAME,
        "USER": os.getenv("DB_USER", ""),
        "PASSWORD": os.getenv("DB_PASSWORD", ""),
        "HOST": os.getenv("DB_HOST", "127.0.0.1"),
        "PORT": os.getenv("DB_PORT", "3306"),
        "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE", "0")),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "charset": "utf8mb4",
            "isolation_level": "read committed",
            "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        },
        "TEST": {"NAME": DB_TEST_NAME, "CHARSET": "utf8mb4"},
    }
}
AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation." + x}
    for x in [
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    ]
]
PASSWORD_RESET_TIMEOUT = 3600
LANGUAGE_CODE = "vi"
TIME_ZONE = os.getenv("BUSINESS_TIME_ZONE", "Asia/Ho_Chi_Minh")
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
STATIC_URL = "/static/"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "sessionid")
CSRF_COOKIE_NAME = os.getenv("CSRF_COOKIE_NAME", "csrftoken")
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = APP_ENV == "production"
CSRF_COOKIE_SECURE = APP_ENV == "production"
SECURE_SSL_REDIRECT = APP_ENV == "production"
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOWED_ORIGINS = csv("CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://localhost:5174")
CSRF_TRUSTED_ORIGINS = csv("CSRF_TRUSTED_ORIGINS", "http://localhost:5173,http://localhost:5174")
if DEV_PUBLIC_ORIGIN:
    CORS_ALLOWED_ORIGINS.append(DEV_PUBLIC_ORIGIN)
    CSRF_TRUSTED_ORIGINS.append(DEV_PUBLIC_ORIGIN)
CUSTOMER_FRONTEND_URL, VNPAY_RETURN_URL = storefront_urls(
    DEV_PUBLIC_ORIGIN,
    os.getenv("CUSTOMER_FRONTEND_URL", "http://localhost:5173"),
    os.getenv("VNPAY_RETURN_URL", ""),
)
ADMIN_FRONTEND_URL = os.getenv("ADMIN_FRONTEND_URL", "http://localhost:5174")
EMAIL_DELIVERY_MODE = os.getenv("EMAIL_DELIVERY_MODE", "console")
EMAIL_BACKEND = (
    "django.core.mail.backends.console.EmailBackend"
    if EMAIL_DELIVERY_MODE == "console"
    else "django.core.mail.backends.smtp.EmailBackend"
)
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_USE_TLS = flag("EMAIL_USE_TLS", True)
EMAIL_USE_SSL = flag("EMAIL_USE_SSL", False)
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "development@localhost")
EMAIL_TIMEOUT = 10
ORDER_PENDING_TTL_MINUTES = int(os.getenv("ORDER_PENDING_TTL_MINUTES", "30"))
GOOGLE_LOGIN_ENABLED = flag("GOOGLE_LOGIN_ENABLED")
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "")
GOOGLE_REDIRECT_URIS = csv("GOOGLE_REDIRECT_URIS", GOOGLE_REDIRECT_URI) or (
    [GOOGLE_REDIRECT_URI] if GOOGLE_REDIRECT_URI else []
)
if GOOGLE_LOGIN_ENABLED and not (
    GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and GOOGLE_REDIRECT_URIS
):
    raise ImproperlyConfigured("Google login requires a client ID, secret and registered callback.")
FACEBOOK_LOGIN_ENABLED = flag("FACEBOOK_LOGIN_ENABLED")
FACEBOOK_APP_ID = os.getenv("FACEBOOK_APP_ID", "")
FACEBOOK_APP_SECRET = os.getenv("FACEBOOK_APP_SECRET", "")
FACEBOOK_REDIRECT_URI = os.getenv("FACEBOOK_REDIRECT_URI", "")
FACEBOOK_REDIRECT_URIS = csv("FACEBOOK_REDIRECT_URIS", FACEBOOK_REDIRECT_URI) or (
    [FACEBOOK_REDIRECT_URI] if FACEBOOK_REDIRECT_URI else []
)
FACEBOOK_GRAPH_VERSION = os.getenv("FACEBOOK_GRAPH_VERSION", "v25.0")
if FACEBOOK_LOGIN_ENABLED and not (
    FACEBOOK_APP_ID and FACEBOOK_APP_SECRET and FACEBOOK_REDIRECT_URIS
):
    raise ImproperlyConfigured("Facebook login requires an app ID, secret and registered callback.")
GEMINI_ENABLED = flag("GEMINI_ENABLED")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite"
GEMINI_EMBEDDING_MODEL = os.getenv("GEMINI_EMBEDDING_MODEL", "").strip() or "gemini-embedding-2"
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite").strip()
GEMINI_REQUEST_BUDGET_SECONDS = max(
    5, min(60, float(os.getenv("GEMINI_REQUEST_BUDGET_SECONDS", "30")))
)
GEMINI_MODEL_TIMEOUT_SECONDS = max(
    2, min(30, float(os.getenv("GEMINI_MODEL_TIMEOUT_SECONDS", "12")))
)
RAG_ANSWER_CACHE_SECONDS = max(0, min(3600, int(os.getenv("RAG_ANSWER_CACHE_SECONDS", "300"))))
RAG_INDEX_PATH = BASE_DIR.parent / ".runtime" / "rag" / "index.json"
VNPAY_SANDBOX_ENABLED = flag("VNPAY_SANDBOX_ENABLED")
VNPAY_TMN_CODE = os.getenv("VNPAY_TMN_CODE", "").strip()
VNPAY_HASH_SECRET = os.getenv("VNPAY_HASH_SECRET", "")
if VNPAY_SANDBOX_ENABLED and (
    APP_ENV == "production" or not (VNPAY_TMN_CODE and VNPAY_HASH_SECRET and VNPAY_RETURN_URL)
):
    raise ImproperlyConfigured(
        "VNPay sandbox requires merchant credentials/return URL and a non-production environment."
    )
if GEMINI_ENABLED and not GEMINI_API_KEY:
    raise ImproperlyConfigured("Gemini requires GEMINI_API_KEY in the backend environment.")
if APP_ENV == "production" and (
    DEBUG or EMAIL_DELIVERY_MODE != "smtp" or not EMAIL_HOST or not DEFAULT_FROM_EMAIL
):
    raise ImproperlyConfigured("Production requires debug=false and configured SMTP.")
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["common.authentication.CsrfSessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "DEFAULT_PAGINATION_CLASS": "common.pagination.StandardPagination",
    "PAGE_SIZE": 20,
    "EXCEPTION_HANDLER": "common.errors.exception_handler",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "120/min",
        "user": "300/min",
        "auth": "10/min",
        "payment": "10/min",
        "feedback": "10/min",
        "chat": "8/min",
    },
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "COERCE_DECIMAL_TO_STRING": True,
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Tech Retail API",
    "VERSION": "1.0.0",
    "COMPONENT_SPLIT_REQUEST": True,
    "POSTPROCESSING_HOOKS": [
        "drf_spectacular.hooks.postprocess_schema_enums",
        "common.schema.errors_hook",
    ],
}
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"oauth_query": {"()": "common.logging.RedactOAuthQuery"}},
    "formatters": {
        "dev_server": {
            "()": "django.utils.log.ServerFormatter",
            "format": "[{server_time}] {message}",
            "style": "{",
        }
    },
    "handlers": {
        "dev_server": {
            "class": "logging.StreamHandler",
            "formatter": "dev_server",
            "filters": ["oauth_query"],
        }
    },
    "loggers": {"django.server": {"handlers": ["dev_server"], "level": "INFO", "propagate": False}},
}

# Local provider diagnostics contain only model/method, HTTP status and exception type.
if DEBUG and APP_ENV == "development":
    ai_log_directory = BASE_DIR.parent / ".runtime"
    ai_log_directory.mkdir(parents=True, exist_ok=True)
    LOGGING["handlers"]["ai_file"] = {
        "class": "logging.handlers.RotatingFileHandler",
        "filename": str(ai_log_directory / "ai.log"),
        "maxBytes": 1_000_000,
        "backupCount": 2,
        "encoding": "utf-8",
        "formatter": "dev_server",
    }
    LOGGING["loggers"]["tech_retail.ai"] = {
        "handlers": ["dev_server", "ai_file"],
        "level": "WARNING",
        "propagate": False,
    }
