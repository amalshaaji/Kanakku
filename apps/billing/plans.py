"""Platform-only plan provisioning with durable ambiguous-request protection."""

import re

from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.services import record_event
from apps.billing.models import BillingPlan
from apps.billing.provider import BillingUnavailable, api, configured
from apps.billing.services import validate_plan


def require_plan_operator(actor):
    operator = (
        get_user_model()
        .objects.filter(
            pk=getattr(actor, "pk", None),
            is_active=True,
            is_staff=True,
            is_superuser=True,
        )
        .first()
    )
    if (
        not operator
        or not EmailAddress.objects.filter(
            user=operator, email__iexact=operator.email, verified=True
        ).exists()
        or not Authenticator.objects.filter(user=operator, type="totp").exists()
    ):
        raise PermissionDenied


def _validate_binding(plan, entity):
    provider_id = entity.get("id")
    if (
        plan.mode != settings.RAZORPAY_MODE
        or not isinstance(provider_id, str)
        or not re.fullmatch(r"plan_[A-Za-z0-9]{1,75}", provider_id)
        or (plan.razorpay_plan_id and plan.razorpay_plan_id != provider_id)
        or entity.get("entity") != "plan"
        or entity.get("period") != "monthly"
        or type(entity.get("interval")) is not int
        or entity["interval"] != 1
        or not isinstance(entity.get("item"), dict)
        or type(entity["item"].get("amount")) is not int
        or entity["item"]["amount"] != plan.amount_paise
        or entity["item"].get("currency") != "INR"
        or not isinstance(entity.get("notes"), dict)
        or entity["notes"].get("app_plan") != str(plan.pk)
    ):
        raise BillingUnavailable


def provision_plan(*, plan_id, actor):
    require_plan_operator(actor)
    with transaction.atomic():
        plan = BillingPlan.objects.select_for_update().get(pk=plan_id)
        if plan.mode != settings.RAZORPAY_MODE or not configured():
            raise BillingUnavailable
        if plan.razorpay_plan_id:
            validate_plan(plan)
            return plan
        if plan.provisioning_started_at:
            raise ValidationError(
                "Plan creation was already attempted. Verify and recover its "
                "provider reference before retrying."
            )
        plan.full_clean()
        plan.provisioning_started_at = timezone.now()
        plan.save(update_fields=["provisioning_started_at"])
        record_event(
            tenant=None,
            actor=actor,
            action="billing.plan_provisioning_started",
            entity_type="billing_plan",
            entity_id=plan.pk,
        )
    # Commit the attempt before the outbound request. A network timeout does not
    # establish whether Razorpay created the plan; repeating POST could duplicate it.
    entity = api(
        "POST",
        "plans",
        {
            "period": "monthly",
            "interval": 1,
            "item": {"name": plan.name, "amount": plan.amount_paise, "currency": "INR"},
            "notes": {"app_plan": str(plan.pk)},
        },
    )
    _validate_binding(plan, entity)
    with transaction.atomic():
        require_plan_operator(actor)
        current = BillingPlan.objects.select_for_update().get(pk=plan.pk)
        _validate_binding(current, entity)
        current.razorpay_plan_id = entity["id"]
        current.save(update_fields=["razorpay_plan_id"])
        record_event(
            tenant=None,
            actor=actor,
            action="billing.plan_provisioned",
            entity_type="billing_plan",
            entity_id=current.pk,
        )
    return current


@transaction.atomic
def recover_plan(*, plan_id, provider_id, actor):
    require_plan_operator(actor)
    plan = BillingPlan.objects.select_for_update().get(pk=plan_id)
    if not re.fullmatch(r"plan_[A-Za-z0-9]{1,75}", provider_id):
        raise BillingUnavailable
    entity = api("GET", f"plans/{provider_id}")
    _validate_binding(plan, entity)
    if entity["id"] != provider_id:
        raise BillingUnavailable
    if plan.razorpay_plan_id == provider_id:
        return plan
    plan.razorpay_plan_id = provider_id
    plan.save(update_fields=["razorpay_plan_id"])
    record_event(
        tenant=None,
        actor=actor,
        action="billing.plan_reference_recovered",
        entity_type="billing_plan",
        entity_id=plan.pk,
    )
    return plan


@transaction.atomic
def publish_plan(*, plan_id, actor):
    require_plan_operator(actor)
    plan = BillingPlan.objects.select_for_update().get(pk=plan_id)
    if not plan.razorpay_plan_id:
        raise ValidationError("Create and verify this plan in Razorpay first.")
    validate_plan(plan)
    if not plan.published:
        plan.published = True
        plan.visible = True
        plan.save(update_fields=["published", "visible"])
        record_event(
            tenant=None,
            actor=actor,
            action="billing.plan_published",
            entity_type="billing_plan",
            entity_id=plan.pk,
        )
    return plan
