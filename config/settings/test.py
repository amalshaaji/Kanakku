"""Test settings. Database configuration remains PostgreSQL-only."""

from . import base as base_settings
from .base import *  # noqa: F403

SECRET_KEY = SECRET_KEY or "test-only-key-not-used-outside-test-settings"  # noqa: F405
ALLOWED_HOSTS = ["testserver", "localhost"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
DEPLOYMENT_ENVIRONMENT = "test"
RUNTIME_ALERTS_ENABLED = False
RUNTIME_ALERT_EMAILS = []
BILLING_ONBOARDING_ENABLED = True
# Never inherit real payment credentials from the developer's Live .env. Billing
# tests opt in explicitly with synthetic values and mocked provider responses.
RAZORPAY_MODE = "test"
RAZORPAY_ENABLED = False
RAZORPAY_WEBHOOKS_ENABLED = False
RAZORPAY_STANDARD_ENABLED = False
RAZORPAY_KEY_ID = ""
RAZORPAY_KEY_SECRET = ""
RAZORPAY_WEBHOOK_SECRETS = []
SUBSCRIPTIONS_ENFORCED = False

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

MIDDLEWARE = [
    item
    for item in base_settings.MIDDLEWARE
    if item != "whitenoise.middleware.WhiteNoiseMiddleware"
]
