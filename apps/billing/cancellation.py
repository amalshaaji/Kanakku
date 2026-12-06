"""Explicit operator recovery when a cancellation response was lost."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.services import record_event
from apps.billing.models import Subscription
from apps.billing.plans import require_plan_operator
from apps.billing.services import reconcile
from apps.tenants.models import Tenant


@transaction.atomic
def confirm_cancellation(*, subscription_id, actor, provider_confirmed):
    require_plan_operator(actor)
    if provider_confirmed is not True:
        raise ValidationError(
            "First verify the cancellation in the merchant dashboard."
        )
    reference = Subscription.objects.get(pk=subscription_id)
    Tenant.objects.select_for_update().get(pk=reference.tenant_id)
    subscription = reconcile(reference.pk)
    if not subscription.cancellation_requested_at:
        raise ValidationError("No cancellation request exists for this subscription.")
    if subscription.cancellation_confirmed_at:
        return subscription
    if (
        subscription.status != "active"
        or subscription.current_end != subscription.cancellation_effective_at
    ):
        raise ValidationError("The paid period changed; investigate before confirming.")
    subscription.cancellation_confirmed_at = timezone.now()
    subscription.save(update_fields=["cancellation_confirmed_at"])
    record_event(
        tenant=subscription.tenant,
        actor=actor,
        action="billing.cancellation_operator_confirmed",
        entity_type="subscription",
        entity_id=subscription.pk,
    )
    return subscription
