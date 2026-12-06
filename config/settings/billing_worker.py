"""Headless scheduler settings; never use these to serve HTTP requests."""

import os
from urllib.parse import parse_qs, urlsplit

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403

database_url = os.environ.get("DATABASE_URL", "")
database = urlsplit(database_url)
if (
    database.scheme not in {"postgres", "postgresql"}
    or not database.hostname
    or "-pooler" in database.hostname
    or parse_qs(database.query).get("sslmode", [""])[-1]
    not in {"require", "verify-ca", "verify-full"}
):
    raise ImproperlyConfigured(
        "Billing worker requires an explicit direct TLS PostgreSQL URL."
    )

# This process creates no web sessions and must not expose a web listener.
SECRET_KEY = os.environ.get("SECRET_KEY", "")
if len(SECRET_KEY) < 50:
    raise ImproperlyConfigured("Configure a separate strong billing worker SECRET_KEY.")
DEPLOYMENT_ENVIRONMENT = "production" if RAZORPAY_MODE == "live" else "staging"  # noqa: F405
EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"
RUNTIME_ALERTS_ENABLED = False
