"""Bounded billing maintenance and aggregate operational checks."""

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection
from django.db.models import F, Q
from django.utils import timezone

from apps.billing.models import (
    BillingEvent,
    BillingMaintenance,
    CheckoutOrder,
    Subscription,
)
from apps.billing.provider import BillingUnavailable, configured
from apps.billing.services import process_event, reconcile
from apps.billing.standard import ProviderAuthError, reconcile_order
from apps.billing.standard import configured as standard_configured


def run_maintenance(limit=50):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValidationError("Use a batch size from 1 to 100.")
    if not configured() and not standard_configured():
        raise BillingUnavailable
    if getattr(settings, "DATABASE_IS_POOLED", False):
        raise ValidationError("Billing maintenance requires a direct database URL.")
    # A session lock also serializes runs launched outside the GitHub scheduler.
    lock_id = 8842601 if settings.RAZORPAY_MODE == "test" else 8842602
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [lock_id])
        acquired = cursor.fetchone()[0]
    if not acquired:
        raise ValidationError("Another billing maintenance run is in progress.")
    try:
        return _run_maintenance(limit)
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [lock_id])


def _run_maintenance(limit):
    state, _ = BillingMaintenance.objects.get_or_create(mode=settings.RAZORPAY_MODE)
    state.started_at = timezone.now()
    state.finished_at = None
    state.save(update_fields=["started_at", "finished_at"])
    counts = {"events": 0, "subscriptions": 0, "orders": 0, "failures": 0}
    try:
        if configured():
            events = list(
                BillingEvent.objects.filter(
                    mode=settings.RAZORPAY_MODE, processed_at__isnull=True
                )
                .order_by(F("last_attempted_at").asc(nulls_first=True), "received_at")
                .values_list("pk", flat=True)[:limit]
            )
            subscriptions = list(
                Subscription.objects.filter(
                    plan__mode=settings.RAZORPAY_MODE, provider_id__isnull=False
                )
                .order_by(F("last_attempted_at").asc(nulls_first=True), "pk")
                .values_list("pk", flat=True)[:limit]
            )
            for model, ids, action, label, field in (
                (BillingEvent, events, process_event, "events", "last_attempted_at"),
                (
                    Subscription,
                    subscriptions,
                    reconcile,
                    "subscriptions",
                    "last_attempted_at",
                ),
            ):
                for pk in ids:
                    model.objects.filter(pk=pk).update(**{field: timezone.now()})
                    try:
                        action(pk)
                    except BillingUnavailable:
                        counts["failures"] += 1
                    else:
                        counts[label] += 1
        if standard_configured():
            orders = list(
                CheckoutOrder.objects.filter(
                    mode=settings.RAZORPAY_MODE,
                    paid_at__isnull=True,
                    provider_id__isnull=False,
                )
                .order_by(F("last_checked_at").asc(nulls_first=True), "created_at")
                .values_list("pk", flat=True)[:limit]
            )
            for pk in orders:
                CheckoutOrder.objects.filter(pk=pk).update(
                    last_checked_at=timezone.now()
                )
                try:
                    reconcile_order(pk)
                except (ValidationError, ProviderAuthError, RuntimeError):
                    counts["failures"] += 1
                else:
                    counts["orders"] += 1
    except Exception:
        counts["failures"] += 1
        raise
    finally:
        state.finished_at = timezone.now()
        state.failures = counts["failures"]
        if not state.failures:
            state.succeeded_at = state.finished_at
        state.save(update_fields=["finished_at", "failures", "succeeded_at"])
    return counts


def billing_health(*, max_age_minutes=60):
    now = timezone.now()
    cutoff = now - timedelta(minutes=max_age_minutes)
    mode = settings.RAZORPAY_MODE
    state = BillingMaintenance.objects.filter(mode=mode).first()
    subscriptions = Subscription.objects.filter(plan__mode=mode)
    counts = {
        "overdue_events": BillingEvent.objects.filter(
            mode=mode, processed_at__isnull=True, received_at__lt=cutoff
        ).count(),
        "stale_subscriptions": subscriptions.filter(
            Q(last_synced_at__isnull=True) | Q(last_synced_at__lt=cutoff),
            status__in=["active", "pending", "halted", "paused", "authenticated"],
        ).count(),
        "unbound_subscriptions": subscriptions.filter(
            provider_id__isnull=True, created_at__lt=cutoff
        ).count(),
        "unconfirmed_cancellations": subscriptions.filter(
            cancellation_requested_at__lt=cutoff,
            cancellation_confirmed_at__isnull=True,
        ).count(),
        "cancellation_period_overrun": subscriptions.filter(
            cancellation_confirmed_at__isnull=False,
            cancellation_effective_at__lte=now,
            status__in=["active", "pending", "halted", "paused"],
        ).count(),
        "unbound_orders": CheckoutOrder.objects.filter(
            mode=mode, provider_id__isnull=True, created_at__lt=cutoff
        ).count(),
        "stale_orders": CheckoutOrder.objects.filter(
            Q(last_checked_at__isnull=True) | Q(last_checked_at__lt=cutoff),
            mode=mode,
            paid_at__isnull=True,
            provider_id__isnull=False,
            created_at__lt=cutoff,
        ).count(),
    }
    issues = [name for name, value in counts.items() if value]
    if not state or not state.succeeded_at or state.succeeded_at < cutoff:
        issues.append("maintenance_stale")
    if state and (state.failures or not state.finished_at):
        issues.append("maintenance_incomplete")
    return {"mode": mode, "healthy": not issues, "issues": issues, "counts": counts}
