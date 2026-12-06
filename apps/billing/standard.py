"""Standard Checkout: server-owned orders and captured payment verification."""

import hashlib
import hmac
import json
import re
import uuid

import razorpay
import requests
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from apps.audit.services import record_event
from apps.billing.models import CheckoutOrder, PlanSelection
from apps.billing.services import require_billing_access


class ProviderAuthError(Exception):
    pass


class BoundedSession(requests.Session):
    def request(self, method, url, **kwargs):
        kwargs.update(timeout=10, allow_redirects=False)
        response = super().request(method, url, **kwargs)
        if response.status_code == 401:
            raise ProviderAuthError
        return response


def configured():
    mode = settings.RAZORPAY_MODE
    return bool(
        settings.RAZORPAY_STANDARD_ENABLED
        and mode in {"test", "live"}
        and settings.RAZORPAY_KEY_ID.startswith(f"rzp_{mode}_")
        and settings.RAZORPAY_KEY_SECRET
    )


def client():
    return razorpay.Client(
        auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
        session=BoundedSession(),
        retry_enabled=False,
    )


def provider_call(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except ProviderAuthError:
        raise
    except Exception:
        raise RuntimeError("Payment provider unavailable") from None


@transaction.atomic
def reconcile_order(order_id, *, provider_id=None, actor=None):
    """Recover capture without a browser callback; never grants subscription access."""
    from apps.billing.plans import require_plan_operator
    from apps.tenants.models import Tenant

    if not configured():
        raise RuntimeError("Payment provider unavailable")
    reference = CheckoutOrder.objects.get(pk=order_id)
    Tenant.objects.select_for_update().get(pk=reference.tenant_id)
    order = CheckoutOrder.objects.select_for_update().get(pk=order_id)
    if order.mode != settings.RAZORPAY_MODE:
        raise ValidationError("Order belongs to a different billing environment.")
    if provider_id is not None:
        require_plan_operator(actor)
        if order.provider_id and order.provider_id != provider_id:
            raise ValidationError("Order already has a different provider reference.")
    else:
        provider_id = order.provider_id
    if not isinstance(provider_id, str) or not re.fullmatch(
        r"order_[A-Za-z0-9]{1,74}", provider_id
    ):
        raise ValidationError("Order creation needs operator recovery.")
    sdk = client()
    remote = provider_call(sdk.order.fetch, provider_id)
    if (
        remote.get("id") != provider_id
        or type(remote.get("amount")) is not int
        or remote["amount"] != order.amount
        or remote.get("currency") != order.currency
        or remote.get("receipt") != order.id.hex
        or remote.get("status") not in {"created", "attempted", "paid"}
    ):
        raise ValidationError("Provider order does not match the local attempt.")
    if provider_id != order.provider_id:
        order.provider_id = provider_id
        order.save(update_fields=["provider_id"])
        record_event(
            tenant=order.tenant,
            actor=actor,
            action="billing.order_reference_recovered",
            entity_type="billing.CheckoutOrder",
            entity_id=order.pk,
        )
    payments = provider_call(sdk.order.payments, provider_id)
    rows = payments.get("items")
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValidationError("Invalid provider payment list.")
    captured = []
    for payment in rows:
        if not isinstance(payment, dict):
            raise ValidationError("Invalid provider payment.")
        if payment.get("status") != "captured":
            continue
        if (
            not re.fullmatch(r"pay_[A-Za-z0-9]{1,76}", str(payment.get("id", "")))
            or payment.get("order_id") != provider_id
            or type(payment.get("amount")) is not int
            or payment["amount"] != order.amount
            or payment.get("currency") != order.currency
            or payment.get("captured") is not True
        ):
            raise ValidationError("Captured payment does not match the order.")
        captured.append(payment)
    if len(captured) > 1 or (remote["status"] == "paid" and len(captured) != 1):
        raise ValidationError("Provider payment state needs operator review.")
    if captured:
        payment = captured[0]
        if remote["status"] != "paid" or (
            order.payment_id and order.payment_id != payment["id"]
        ):
            raise ValidationError("Provider payment state needs operator review.")
        if not order.paid_at:
            order.payment_id = payment["id"]
            order.paid_at = timezone.now()
            order.save(update_fields=["payment_id", "paid_at"])
            record_event(
                tenant=order.tenant,
                actor=actor,
                action="billing.order_payment_reconciled",
                entity_type="billing.CheckoutOrder",
                entity_id=order.pk,
                metadata={"captured": True, "mode": order.mode},
            )
    order.last_checked_at = timezone.now()
    order.save(update_fields=["last_checked_at"])
    return order


def error(message, status=400):
    return JsonResponse({"error": message}, status=status)


def authorize(request):
    if not request.user.is_authenticated:
        return error("Sign in before checkout.", 401)
    try:
        require_billing_access(request.tenant, request.user, owner_only=True)
    except PermissionDenied:
        return error("Only the business owner can pay.", 403)
    if not configured():
        return error("Standard Checkout is not configured.", 503)
    return None


def payload(request):
    if request.content_type != "application/json" or len(request.body) > 4096:
        raise ValueError
    value = json.loads(request.body)
    if not isinstance(value, dict):
        raise ValueError
    return value


@require_GET
def checkout_page(request):
    if denied := authorize(request):
        return denied
    selection = (
        PlanSelection.objects.filter(tenant=request.tenant)
        .select_related("plan")
        .first()
    )
    if not selection or selection.plan.mode != settings.RAZORPAY_MODE:
        return error("Choose a plan in the current billing environment first.")
    if not (selection.plan.visible or selection.plan.published):
        return error("This plan is unavailable.")
    if selection.plan.mode == "live" and not selection.plan.published:
        return error("Payments for this Live plan are not enabled yet.")
    return render(
        request,
        "billing/standard.html",
        {
            "plan": selection.plan,
            "test_mode": settings.RAZORPAY_MODE == "test",
            "checkout_config": {
                "key": settings.RAZORPAY_KEY_ID,
                "name": "KanakkuPro",
                "storage_key": f"standard:{request.tenant.pk}:{selection.plan.pk}",
            },
        },
    )


@require_POST
def create_order(request):
    if denied := authorize(request):
        return denied
    try:
        data = payload(request)
        attempt = uuid.UUID(data["attempt_id"])
        with transaction.atomic():
            require_billing_access(
                request.tenant, request.user, owner_only=True, lock=True
            )
            selection = PlanSelection.objects.select_related("plan").get(
                tenant=request.tenant
            )
            plan = selection.plan
            if plan.mode != settings.RAZORPAY_MODE or not (
                plan.visible or plan.published
            ):
                raise ValueError
            if plan.mode == "live" and not plan.published:
                raise ValueError
            if type(plan.amount_paise) is not int or plan.amount_paise < 100:
                raise ValueError
            # Ignore browser prices: a supplied amount must match the catalogue.
            if "amount" in data and (
                type(data["amount"]) is not int or data["amount"] != plan.amount_paise
            ):
                raise ValueError
            if data.get("currency", "INR") != "INR":
                raise ValueError
            order, created = CheckoutOrder.objects.get_or_create(
                id=attempt,
                defaults={
                    "tenant": request.tenant,
                    "actor": request.user,
                    "plan": plan,
                    "mode": plan.mode,
                    "amount": plan.amount_paise,
                },
            )
            if (
                order.tenant_id != request.tenant.pk
                or order.actor_id != request.user.pk
            ):
                return error("Order not found.", 404)
            if (
                order.plan_id != plan.pk
                or order.mode != settings.RAZORPAY_MODE
                or order.amount != plan.amount_paise
            ):
                return error("Your plan changed. Start a new checkout.", 409)
            if order.signature_verified_at or order.paid_at:
                return error("This order already has a verified payment.", 409)
            if not created and not order.provider_id:
                return error(
                    "Order creation needs operator review. Do not retry payment.", 409
                )
        if created:
            remote = provider_call(
                client().order.create,
                data={
                    "amount": order.amount,
                    "currency": order.currency,
                    "receipt": order.id.hex,
                    "partial_payment": False,
                },
            )
            if (
                not re.fullmatch(r"order_[A-Za-z0-9]{1,74}", str(remote.get("id", "")))
                or type(remote.get("amount")) is not int
                or remote["amount"] != order.amount
                or remote.get("currency") != order.currency
                or remote.get("receipt") != order.id.hex
            ):
                raise RuntimeError("Invalid provider order")
            order.provider_id = remote["id"]
            order.save(update_fields=["provider_id"])
        return JsonResponse(
            {
                "order_id": order.provider_id,
                "amount": order.amount,
                "currency": order.currency,
            }
        )
    except (KeyError, TypeError, ValueError, PlanSelection.DoesNotExist):
        return error(
            "Invalid order or amount. Choose a plan; minimum amount is 100 paise."
        )
    except ProviderAuthError:
        return error("Payment provider authentication failed.", 401)
    except (PermissionDenied, ValidationError):
        return error("Checkout permission changed.", 403)
    except Exception:
        return error("Order creation failed. Contact support before retrying.", 500)


@require_POST
def verify_payment(request):
    if denied := authorize(request):
        return denied
    try:
        data = payload(request)
        order_id = data["razorpay_order_id"]
        payment_id = data["razorpay_payment_id"]
        signature = data["razorpay_signature"]
        if (
            not isinstance(order_id, str)
            or not re.fullmatch(r"order_[A-Za-z0-9]{1,74}", order_id)
            or not isinstance(payment_id, str)
            or not re.fullmatch(r"pay_[A-Za-z0-9]{1,76}", payment_id)
            or not isinstance(signature, str)
            or not re.fullmatch(r"[a-f0-9]{64}", signature)
        ):
            raise ValueError
        with transaction.atomic():
            require_billing_access(
                request.tenant, request.user, owner_only=True, lock=True
            )
            order = CheckoutOrder.objects.select_for_update().get(
                tenant=request.tenant,
                actor=request.user,
                provider_id=order_id,
                mode=settings.RAZORPAY_MODE,
            )
            expected = hmac.new(
                settings.RAZORPAY_KEY_SECRET.encode(),
                f"{order.provider_id}|{payment_id}".encode(),
                hashlib.sha256,
            ).hexdigest()
            if not hmac.compare_digest(expected, signature):
                return error("Payment signature does not match.")
            if order.payment_id and order.payment_id != payment_id:
                return error(
                    "A different payment is already verified for this order.", 409
                )
            if order.paid_at:
                return JsonResponse({"success": True, "paid": True})
            payment = provider_call(client().payment.fetch, payment_id)
            if (
                payment.get("id") != payment_id
                or payment.get("order_id") != order.provider_id
                or type(payment.get("amount")) is not int
                or payment["amount"] != order.amount
                or payment.get("currency") != order.currency
            ):
                return error("Payment details do not match this order.")
            order.payment_id = payment_id
            order.signature_verified_at = timezone.now()
            if payment.get("status") == "captured" and payment.get("captured") is True:
                order.paid_at = timezone.now()
            order.save(update_fields=["payment_id", "signature_verified_at", "paid_at"])
            record_event(
                tenant=request.tenant,
                actor=request.user,
                action="billing.order_payment_verified",
                entity_type="billing.CheckoutOrder",
                entity_id=order.pk,
                correlation_id=request.request_id,
                metadata={"captured": bool(order.paid_at), "mode": order.mode},
            )
            return JsonResponse({"success": True, "paid": bool(order.paid_at)})
    except (KeyError, TypeError, ValueError, CheckoutOrder.DoesNotExist):
        return error("Missing or invalid payment fields or order.")
    except ProviderAuthError:
        return error("Payment provider authentication failed.", 401)
    except (PermissionDenied, ValidationError):
        return error("Checkout permission changed.", 403)
    except Exception:
        return error(
            "Payment verification unavailable. Do not pay again; retry verification.",
            500,
        )
