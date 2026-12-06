"""Bounded Razorpay API access; provider errors never expose response bodies."""

import base64
import hashlib
import hmac
import json
import re
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings


class BillingUnavailable(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def configured():
    mode = settings.RAZORPAY_MODE
    return bool(
        settings.RAZORPAY_ENABLED
        and mode in {"test", "live"}
        and settings.RAZORPAY_KEY_ID.startswith(f"rzp_{mode}_")
        and settings.RAZORPAY_KEY_SECRET
        and settings.RAZORPAY_WEBHOOK_SECRETS
    )


def api(method, path, data=None):
    if not configured() or not re.fullmatch(
        r"(?:plans(?:/plan_[A-Za-z0-9]+)?|subscriptions"
        r"(?:/sub_[A-Za-z0-9]+(?:/cancel)?)?)", path
    ):
        raise BillingUnavailable
    credential = base64.b64encode(
        f"{settings.RAZORPAY_KEY_ID}:{settings.RAZORPAY_KEY_SECRET}".encode()
    ).decode()
    request = Request(
        "https://api.razorpay.com/v1/" + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={
            "Authorization": "Basic " + credential,
            "Content-Type": "application/json",
        },
        method=method,
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=10) as response:
            body = response.read(65537)
        if len(body) > 65536:
            raise ValueError
        result = json.loads(body)
        if not isinstance(result, dict):
            raise ValueError
        return result
    except Exception:
        raise BillingUnavailable from None


def webhooks_configured():
    return configured() or bool(
        settings.RAZORPAY_WEBHOOKS_ENABLED
        and settings.RAZORPAY_MODE in {"test", "live"}
        and settings.RAZORPAY_WEBHOOK_SECRETS
    )


def valid_signature(body, signature):
    if not webhooks_configured() or not re.fullmatch(r"[a-f0-9]{64}", signature):
        return False
    return any(
        hmac.compare_digest(
            hmac.new(secret.encode(), body, hashlib.sha256).hexdigest(), signature
        )
        for secret in settings.RAZORPAY_WEBHOOK_SECRETS
    )
