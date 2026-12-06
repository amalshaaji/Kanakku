import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone

from apps.audit.services import record_event
from apps.billing.models import BillingEvent, BillingPlan, PlanSelection, Subscription
from apps.billing.provider import BillingUnavailable, api, configured, valid_signature
from apps.sales.models import Invoice
from apps.tenants.models import Invitation, Tenant, TenantMembership


def require_billing_access(tenant, actor, *, owner_only=False, lock=False):
    if lock:
        if (
            not Tenant.objects.select_for_update()
            .filter(pk=getattr(tenant, "pk", None), status="active")
            .first()
        ):
            raise PermissionDenied
    member = TenantMembership.objects.filter(
        tenant=tenant,
        user=actor,
        user__is_active=True,
        status="active",
        tenant__status="active",
        role__in=["owner"] if owner_only else ["owner", "admin"],
    )
    if lock:
        member = member.select_for_update()
    if not member.first():
        raise PermissionDenied


@transaction.atomic
def select_plan(*, tenant, actor, plan_code, request_id=""):
    require_billing_access(tenant, actor, owner_only=True, lock=True)
    if Subscription.objects.filter(tenant=tenant).exists():
        raise ValidationError(
            "This business already has a checkout or subscription. "
            "Review its status before changing plans."
        )
    try:
        plan = BillingPlan.objects.get(
            Q(visible=True) | Q(published=True),
            code=plan_code,
            mode=settings.RAZORPAY_MODE,
        )
    except BillingPlan.DoesNotExist:
        raise Http404 from None
    selection = PlanSelection.objects.filter(tenant=tenant).first()
    if selection and selection.plan_id == plan.pk:
        return selection
    if selection:
        selection.plan, selection.selected_by = plan, actor
        selection.save(update_fields=["plan", "selected_by", "selected_at"])
    else:
        selection = PlanSelection.objects.create(
            tenant=tenant, plan=plan, selected_by=actor
        )
    record_event(
        tenant=tenant,
        actor=actor,
        action="billing.plan_selected",
        entity_type="plan_selection",
        entity_id=selection.pk,
        correlation_id=request_id,
        metadata={"plan": plan.code, "mode": plan.mode},
    )
    return selection


def invoice_usage(tenant, now=None):
    local = (now or timezone.now()).astimezone(ZoneInfo(tenant.timezone))
    start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    return Invoice.objects.filter(
        tenant=tenant,
        kind="invoice",
        state="issued",
        issued_at__gte=start,
        issued_at__lt=end,
    ).count()


def access_is_current(subscription, now=None):
    now = now or timezone.now()
    return bool(
        subscription
        and subscription.plan.mode == settings.RAZORPAY_MODE
        and (
            subscription.status == Subscription.Status.ACTIVE
            or (
                subscription.status == Subscription.Status.COMPLETED
                and subscription.paid_cycles == subscription.plan.billing_cycles
            )
            or (
                subscription.status == Subscription.Status.CANCELLED
                and subscription.cancellation_confirmed_at
            )
        )
        and (
            not subscription.cancellation_effective_at
            or now < subscription.cancellation_effective_at
        )
        and subscription.current_start
        and subscription.current_start <= now
        and subscription.current_end
        and now < subscription.current_end
        and subscription.last_synced_at
        and now - timedelta(hours=24) <= subscription.last_synced_at <= now
    )


def enforce_invoice_capacity(tenant):
    if not settings.SUBSCRIPTIONS_ENFORCED:
        return
    # The same tenant lock serializes issuance, checkout and reconciliation.
    Tenant.objects.select_for_update().get(pk=tenant.pk)
    subscription = (
        Subscription.objects.filter(tenant=tenant).select_related("plan").first()
    )
    if not access_is_current(subscription):
        raise ValidationError(
            "An active, verified subscription is required to issue a new invoice. "
            "Contact your business owner."
        )
    limit = subscription.plan.monthly_invoice_limit
    if limit is not None and invoice_usage(tenant) >= limit:
        raise ValidationError(
            "This business has reached its monthly invoice limit. "
            "Contact your business owner."
        )


def team_usage(tenant):
    active = TenantMembership.objects.filter(tenant=tenant, status="active").count()
    pending = Invitation.objects.filter(
        tenant=tenant,
        accepted_at__isnull=True,
        revoked_at__isnull=True,
        expires_at__gt=timezone.now(),
    ).count()
    return {"active": active, "pending": pending, "reserved": active + pending}


def enforce_team_capacity(tenant, role, *, accepting=False):
    if not settings.SUBSCRIPTIONS_ENFORCED:
        return
    Tenant.objects.select_for_update().get(pk=tenant.pk)
    subscription = (
        Subscription.objects.filter(tenant=tenant).select_related("plan").first()
    )
    if not access_is_current(subscription):
        raise ValidationError(
            "An active, verified subscription is required to add a team member."
        )
    plan = subscription.plan
    if plan.owner_admin_only and role not in {"owner", "admin"}:
        raise ValidationError(
            "Basic supports Owner and Admin roles. Choose Admin or review your plan."
        )
    if plan.internal_user_limit is not None:
        additional = 0 if accepting else 1
        if team_usage(tenant)["reserved"] + additional > plan.internal_user_limit:
            raise ValidationError(
                "This business has reached its internal-user limit, including "
                "pending invitations. Revoke an unused invitation or review your plan."
            )


def validate_plan_team_fit(tenant, plan):
    if (
        plan.internal_user_limit is not None
        and team_usage(tenant)["reserved"] > plan.internal_user_limit
    ):
        raise ValidationError(
            "Your current team and pending invitations exceed this plan's user limit."
        )
    if plan.owner_admin_only:
        unsupported_members = (
            TenantMembership.objects.filter(tenant=tenant, status="active")
            .exclude(role__in=["owner", "admin"])
            .exists()
        )
        unsupported_invites = (
            Invitation.objects.filter(
                tenant=tenant,
                accepted_at__isnull=True,
                revoked_at__isnull=True,
                expires_at__gt=timezone.now(),
            )
            .exclude(role__in=["owner", "admin"])
            .exists()
        )
        if unsupported_members or unsupported_invites:
            raise ValidationError(
                "This plan supports Owner and Admin roles. Review existing roles "
                "and pending invitations before subscribing."
            )


def _validate_entity(subscription, entity):
    if (
        entity.get("entity") != "subscription"
        or not re.fullmatch(r"sub_[A-Za-z0-9]{1,76}", str(entity.get("id", "")))
        or (subscription.provider_id and entity["id"] != subscription.provider_id)
        or entity.get("plan_id") != subscription.plan.razorpay_plan_id
        or type(entity.get("quantity")) is not int
        or entity.get("quantity") != 1
        or type(entity.get("total_count")) is not int
        or entity.get("total_count") != subscription.plan.billing_cycles
        or not isinstance(entity.get("notes"), dict)
        or entity["notes"].get("app_subscription") != str(subscription.pk)
        or entity.get("status") not in Subscription.Status.values[1:]
    ):
        raise BillingUnavailable


def _checkout_url(entity):
    url = entity.get("short_url", "")
    if not isinstance(url, str):
        raise BillingUnavailable
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "rzp.io"
        or parsed.username
        or parsed.password
        or not parsed.path.startswith("/i/")
        or parsed.query
        or parsed.fragment
    ):
        raise BillingUnavailable
    return url


def validate_plan(plan):
    remote = api("GET", f"plans/{plan.razorpay_plan_id}")
    if (
        plan.mode != settings.RAZORPAY_MODE
        or remote.get("id") != plan.razorpay_plan_id
        or remote.get("period") != "monthly"
        or type(remote.get("interval")) is not int
        or remote.get("interval") != 1
        or not isinstance(remote.get("item"), dict)
        or remote["item"].get("currency") != "INR"
        or type(remote["item"].get("amount")) is not int
        or remote["item"].get("amount") != plan.amount_paise
    ):
        raise BillingUnavailable


def start_checkout(*, tenant, actor, plan_code, request_id="", require_selection=False):
    require_billing_access(tenant, actor, owner_only=True)
    if tenant.country != "IN" or tenant.currency != "INR":
        raise ValidationError(
            "Monthly subscriptions require an India business using INR."
        )
    if not configured():
        raise BillingUnavailable
    try:
        plan = BillingPlan.objects.get(
            code=plan_code, published=True, mode=settings.RAZORPAY_MODE
        )
    except BillingPlan.DoesNotExist:
        raise Http404 from None
    validate_plan(plan)
    with transaction.atomic():
        require_billing_access(tenant, actor, owner_only=True, lock=True)
        validate_plan_team_fit(tenant, plan)
        subscription = (
            Subscription.objects.filter(tenant=tenant).select_related("plan").first()
        )
        if (
            require_selection
            and not subscription
            and not PlanSelection.objects.filter(tenant=tenant, plan=plan).exists()
        ):
            raise ValidationError(
                "Your plan choice changed. Review it again before checkout."
            )
        if subscription:
            if subscription.plan_id != plan.pk or not subscription.provider_id:
                raise ValidationError(
                    "A checkout is already being prepared or needs operator review. "
                    "Do not start another payment."
                )
            if subscription.status != Subscription.Status.CREATED:
                raise ValidationError(
                    "This business already has a subscription record. "
                    "Contact support before changing it."
                )
            created = False
        else:
            subscription = Subscription.objects.create(tenant=tenant, plan=plan)
            created = True
            record_event(
                tenant=tenant,
                actor=actor,
                action="billing.checkout_started",
                entity_type="subscription",
                entity_id=subscription.pk,
                correlation_id=request_id,
            )
    # Persist the creation attempt first. An ambiguous provider timeout must never
    # lead to a second create request on retry.
    entity = (
        api(
            "POST",
            "subscriptions",
            {
                "plan_id": plan.razorpay_plan_id,
                "total_count": plan.billing_cycles,
                "quantity": 1,
                "customer_notify": False,
                "notes": {"app_subscription": str(subscription.pk)},
            },
        )
        if created
        else api("GET", f"subscriptions/{subscription.provider_id}")
    )
    _validate_entity(subscription, entity)
    if entity["status"] != "created":
        raise ValidationError(
            "Checkout has already been authorised. "
            "Wait for billing verification or contact support."
        )
    url = _checkout_url(entity)
    with transaction.atomic():
        require_billing_access(tenant, actor, owner_only=True, lock=True)
        current = Subscription.objects.select_for_update().get(pk=subscription.pk)
        if current.provider_id is None:
            current.provider_id = entity["id"]
            current.status = Subscription.Status.CREATED
            current.save(update_fields=["provider_id", "status"])
    return url


def _provider_time(value):
    if value is None:
        return None
    if type(value) is int and value == 0:
        return None
    if type(value) is not int or value <= 0:
        raise BillingUnavailable
    try:
        return datetime.fromtimestamp(value, UTC)
    except (ValueError, OverflowError, OSError):
        raise BillingUnavailable from None


@transaction.atomic
def reconcile(subscription_id):
    reference = Subscription.objects.get(pk=subscription_id)
    Tenant.objects.select_for_update().get(pk=reference.tenant_id)
    subscription = (
        Subscription.objects.select_for_update(of=("self",))
        .select_related("plan")
        .get(pk=subscription_id)
    )
    if not subscription.provider_id or subscription.plan.mode != settings.RAZORPAY_MODE:
        raise BillingUnavailable
    # Fetch while holding the tenant lock: concurrent workers cannot overwrite
    # newer state with an earlier in-flight response. Event order is irrelevant.
    entity = api("GET", f"subscriptions/{subscription.provider_id}")
    _validate_entity(subscription, entity)
    start, end = (
        _provider_time(entity.get(k)) for k in ["current_start", "current_end"]
    )
    if start and end and end <= start:
        if entity["status"] == "active":
            raise BillingUnavailable
        start, end = None, None
    paid_cycles = entity.get("paid_count", 0)
    if (
        type(paid_cycles) is not int
        or not 0 <= paid_cycles <= subscription.plan.billing_cycles
    ):
        raise BillingUnavailable
    if entity["status"] == "active" and (
        not start
        or not end
        or type(entity.get("paid_count")) is not int
        or entity["paid_count"] < 1
    ):
        raise BillingUnavailable
    previous = subscription.status
    changed = (previous, subscription.current_start, subscription.current_end) != (
        entity["status"],
        start,
        end,
    )
    subscription.status, subscription.current_start, subscription.current_end = (
        entity["status"],
        start,
        end,
    )
    subscription.last_synced_at = timezone.now()
    subscription.paid_cycles = paid_cycles
    if subscription.cancellation_requested_at and entity["status"] == "cancelled":
        subscription.cancellation_confirmed_at = (
            subscription.cancellation_confirmed_at or subscription.last_synced_at
        )
    subscription.save(
        update_fields=[
            "status",
            "current_start",
            "current_end",
            "last_synced_at",
            "paid_cycles",
            "cancellation_confirmed_at",
        ]
    )
    if changed:
        record_event(
            tenant=subscription.tenant,
            actor=None,
            action="billing.subscription_reconciled",
            entity_type="subscription",
            entity_id=subscription.pk,
            metadata={"from": previous, "to": subscription.status},
        )
    return subscription


def cancel_subscription(*, tenant, actor, subscription_id, confirmed, request_id=""):
    """Persist the intent before POST; uncertain requests require operator review."""
    with transaction.atomic():
        require_billing_access(tenant, actor, owner_only=True, lock=True)
        if confirmed is not True:
            raise ValidationError("Confirm that renewals should stop.")
        subscription = (
            Subscription.objects.select_related("plan")
            .filter(pk=subscription_id, tenant=tenant)
            .first()
        )
        if subscription is None:
            raise Http404
        if not configured() or subscription.plan.mode != settings.RAZORPAY_MODE:
            raise BillingUnavailable
        if subscription.cancellation_confirmed_at:
            return subscription
        if subscription.cancellation_requested_at:
            raise ValidationError(
                "A cancellation request already needs verification. "
                "Contact support before retrying."
            )
        subscription = reconcile(subscription.pk)
        if not access_is_current(subscription) or subscription.status != "active":
            raise ValidationError(
                "End-of-period cancellation requires a verified active paid period. "
                "Contact support for this subscription."
            )
        if subscription.paid_cycles >= subscription.plan.billing_cycles:
            raise ValidationError(
                "This subscription is in its final paid cycle and completes "
                "automatically. No further renewal needs cancelling."
            )
        # Razorpay rejects cycle-end cancellation in the final billing cycle.
        # Do not silently fall back to an immediate cancellation.
        subscription.cancellation_requested_at = timezone.now()
        subscription.cancellation_effective_at = subscription.current_end
        subscription.save(
            update_fields=["cancellation_requested_at", "cancellation_effective_at"]
        )
        record_event(
            tenant=tenant,
            actor=actor,
            action="billing.cancellation_requested",
            entity_type="subscription",
            entity_id=subscription.pk,
            correlation_id=request_id,
        )
    entity = api(
        "POST",
        f"subscriptions/{subscription.provider_id}/cancel",
        {"cancel_at_cycle_end": True},
    )
    _validate_entity(subscription, entity)
    if entity["status"] not in {"active", "cancelled"}:
        raise BillingUnavailable
    if (
        _provider_time(entity.get("current_end"))
        != subscription.cancellation_effective_at
    ):
        raise BillingUnavailable
    with transaction.atomic():
        Tenant.objects.select_for_update().get(pk=tenant.pk)
        subscription = Subscription.objects.select_related("plan").get(
            pk=subscription.pk
        )
        subscription.cancellation_confirmed_at = timezone.now()
        subscription.save(update_fields=["cancellation_confirmed_at"])
        record_event(
            tenant=tenant,
            actor=actor,
            action="billing.cancellation_confirmed",
            entity_type="subscription",
            entity_id=subscription.pk,
            correlation_id=request_id,
        )
    return subscription


def accept_webhook(body, signature, event_id):
    if not valid_signature(body, signature):
        raise PermissionDenied
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", event_id):
        raise ValidationError("Invalid billing event.")
    try:
        payload = json.loads(body)
        event_type = payload["event"]
        entity = payload["payload"]["subscription"]["entity"]
        provider_id = entity["id"]
        if not isinstance(event_type, str) or not re.fullmatch(
            r"subscription\.[a-z_]{1,40}", event_type
        ):
            raise ValueError
        if not isinstance(provider_id, str) or not re.fullmatch(
            r"sub_[A-Za-z0-9]{1,76}", provider_id
        ):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise ValidationError("Invalid billing event.") from None
    event, created = BillingEvent.objects.get_or_create(
        mode=settings.RAZORPAY_MODE,
        provider_event_id=event_id,
        defaults={
            "event_type": event_type,
            "provider_subscription_id": provider_id,
            "body_sha256": hashlib.sha256(body).hexdigest(),
        },
    )
    if not created and event.body_sha256 != hashlib.sha256(body).hexdigest():
        raise ValidationError("Conflicting billing event.")
    return event


@transaction.atomic
def process_event(event_id):
    event = BillingEvent.objects.select_for_update().get(pk=event_id)
    if event.processed_at or event.mode != settings.RAZORPAY_MODE:
        return
    subscription = Subscription.objects.filter(
        provider_id=event.provider_subscription_id, plan__mode=event.mode
    ).first()
    if subscription is None:
        # Retain unbound events for operator review, including creation races.
        raise BillingUnavailable
    reconcile(subscription.pk)
    event.processed_at = timezone.now()
    event.save(update_fields=["processed_at"])


@transaction.atomic
def bind_provider_reference(subscription_id, provider_id):
    """Trusted-operator recovery after an ambiguous creation response."""
    reference = Subscription.objects.get(pk=subscription_id)
    Tenant.objects.select_for_update().get(pk=reference.tenant_id)
    subscription = (
        Subscription.objects.select_for_update(of=("self",))
        .select_related("plan")
        .get(pk=subscription_id)
    )
    if (
        not re.fullmatch(r"sub_[A-Za-z0-9]{1,76}", provider_id)
        or subscription.plan.mode != settings.RAZORPAY_MODE
    ):
        raise BillingUnavailable
    entity = api("GET", f"subscriptions/{provider_id}")
    _validate_entity(subscription, entity)
    if entity["id"] != provider_id:
        raise BillingUnavailable
    subscription.provider_id = provider_id
    subscription.save(update_fields=["provider_id"])
    record_event(
        tenant=subscription.tenant,
        actor=None,
        action="billing.provider_reference_recovered",
        entity_type="subscription",
        entity_id=subscription.pk,
    )
    return reconcile(subscription.pk)
