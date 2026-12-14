"""
Django settings for the wallet-based per-minute session billing service.

One settings file, configured entirely through environment variables.
A local `.env` file is loaded if present; real environment variables always win,
so Docker Compose and CI are unaffected by it.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env", override=False)


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


def env_secret(name: str) -> str:
    """A secret is mandatory outside DEBUG; in DEBUG an obvious dev-only value is used."""
    value = os.environ.get(name)
    if value:
        return value
    if DEBUG:
        return f"dev-only-insecure-{name.lower()}"
    raise ImproperlyConfigured(f"Environment variable {name} must be set when DEBUG is off.")


# --- Core -----------------------------------------------------------------

DEBUG = env_bool("DEBUG", default=False)
SECRET_KEY = env_secret("SECRET_KEY")
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", default="localhost,127.0.0.1")

# Shared secret for the HMAC-signed mock recharge callback.
RECHARGE_WEBHOOK_SECRET = env_secret("RECHARGE_WEBHOOK_SECRET")

# A token-only JSON API: no admin, sessions, messages, templates or static files
# (admin panel and UI are out of scope; token auth needs no cookies or CSRF).
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "rest_framework",
    "rest_framework.authtoken",
    "accounts",
    "wallet",
    "payments",
    "consultations",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
# A missing trailing slash is a JSON 404, never a redirect (which would drop a POST body).
APPEND_SLASH = False
WSGI_APPLICATION = "config.wsgi.application"

AUTH_USER_MODEL = "accounts.User"  # must be set before the first migration
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Database ----------------------------------------------------------------
# PostgreSQL when DB_HOST is set; SQLite fallback otherwise (no row locks there).

if os.environ.get("DB_HOST"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "HOST": os.environ["DB_HOST"],
            "PORT": os.environ.get("DB_PORT", "5432"),
            "NAME": os.environ.get("DB_NAME", "billing"),
            "USER": os.environ.get("DB_USER", "billing"),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            # Services own their transactions; never wrap whole requests.
            "ATOMIC_REQUESTS": False,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
            "ATOMIC_REQUESTS": False,
        }
    }

# --- Auth ------------------------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# --- Time ------------------------------------------------------------------
# Billing does arithmetic on timestamps: always timezone-aware UTC.

USE_TZ = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "en-us"
USE_I18N = False

# --- Django REST Framework -------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",  # public endpoints opt out explicitly
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "EXCEPTION_HANDLER": "common.exceptions.handler",
    "COERCE_DECIMAL_TO_STRING": True,  # money leaves the API as "50.00", never a float
}
