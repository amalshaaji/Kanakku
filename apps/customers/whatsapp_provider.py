import json
import os
import re

import requests

from apps.customers.models import WhatsAppDelivery

Status = WhatsAppDelivery.Status
PHONE_PATTERN = r"\+[1-9]\d{1,14}"
TEMPLATES = {
    "quote": "TWILIO_WHATSAPP_QUOTE_CONTENT_SID",
    "reminder": "TWILIO_WHATSAPP_REMINDER_CONTENT_SID",
    "test": "TWILIO_WHATSAPP_TEST_CONTENT_SID",
}
STATES = {
    "accepted": Status.SUBMITTED,
    "queued": Status.SUBMITTED,
    "sending": Status.SUBMITTED,
    "sent": Status.SENT,
    "delivered": Status.DELIVERED,
    "read": Status.READ,
    "failed": Status.FAILED,
    "undelivered": Status.FAILED,
    "canceled": Status.FAILED,
}


def valid_phone(value):
    return bool(re.fullmatch(PHONE_PATTERN, value, flags=re.ASCII))


def enabled():
    return (
        os.environ.get("WHATSAPP_ENABLED", "").lower() == "true"
        and bool(
            re.fullmatch(r"AC[0-9a-fA-F]{32}", os.environ.get("TWILIO_ACCOUNT_SID", ""))
        )
        and bool(os.environ.get("TWILIO_AUTH_TOKEN"))
        and valid_phone(os.environ.get("TWILIO_WHATSAPP_FROM", ""))
    )


def template_for(kind):
    value = os.environ.get(TEMPLATES[kind], "")
    return value if re.fullmatch(r"HX[0-9a-fA-F]{32}", value) else ""


def request_message(method, suffix, **kwargs):
    account = os.environ["TWILIO_ACCOUNT_SID"]
    try:
        response = requests.request(
            method,
            f"https://api.twilio.com/2010-04-01/Accounts/{account}/Messages{suffix}",
            auth=(account, os.environ["TWILIO_AUTH_TOKEN"]),
            timeout=(3, 8),
            allow_redirects=False,
            **kwargs,
        )
        if 400 <= response.status_code < 500:
            return {"status": "failed"}
        if 200 <= response.status_code < 300:
            payload = response.json()
            return payload if isinstance(payload, dict) else {}
    except (requests.RequestException, ValueError):
        pass
    return {}


def submit(kind, destination, variables=None):
    data = {
        "From": f"whatsapp:{os.environ['TWILIO_WHATSAPP_FROM']}",
        "To": f"whatsapp:{destination}",
        "ContentSid": template_for(kind),
    }
    if variables:
        data["ContentVariables"] = json.dumps(variables)
    payload = request_message("POST", ".json", data=data)
    sid = payload.get("sid") or ""
    if not re.fullmatch(r"(?:SM|MM)[0-9a-fA-F]{32}", sid):
        return "", Status.FAILED if payload.get(
            "status"
        ) == "failed" else Status.PENDING
    return sid, STATES.get(payload.get("status"), Status.SUBMITTED)


def fetch_status(sid):
    if not re.fullmatch(r"(?:SM|MM)[0-9a-fA-F]{32}", sid):
        return None
    payload = request_message("GET", f"/{sid}.json")
    return STATES.get(payload.get("status")) if payload.get("sid") == sid else None
