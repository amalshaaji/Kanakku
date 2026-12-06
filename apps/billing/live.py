"""Read-only technical readiness for the approved Live subscription catalogue."""

from django.conf import settings

from apps.billing.maintenance import billing_health
from apps.billing.models import BillingPlan
from apps.billing.provider import BillingUnavailable, configured
from apps.billing.services import validate_plan
from apps.billing.standard import configured as standard_configured

LIVE_PLAN_CODES = ("basic-299-inr-v1-live", "pro-499-inr-v1-live")


def live_billing_readiness():
    result = {
        "mode": settings.RAZORPAY_MODE
        if settings.RAZORPAY_MODE in {"test", "live"}
        else "invalid",
        "ready": False,
        "issues": [],
        "required_plans": len(LIVE_PLAN_CODES),
        "published_plans": 0,
        "provider_verified_plans": 0,
        "provider_writes": False,
    }
    issues = result["issues"]
    if settings.RAZORPAY_MODE != "live":
        issues.append("live_mode_required")
        return result
    if not configured():
        issues.append("live_subscription_configuration_required")
    if settings.RAZORPAY_STANDARD_ENABLED and not standard_configured():
        issues.append("live_checkout_configuration_required")
    plans = list(
        BillingPlan.objects.filter(
            mode="live", code__in=LIVE_PLAN_CODES, published=True
        ).order_by("code")
    )
    result["published_plans"] = len(plans)
    if len(plans) != len(LIVE_PLAN_CODES):
        issues.append("published_live_plans_required")
    if configured():
        for plan in plans:
            try:
                validate_plan(plan)
            except BillingUnavailable:
                issues.append("live_provider_plan_verification_failed")
                break
            result["provider_verified_plans"] += 1
    health = billing_health()
    result["maintenance_healthy"] = health["healthy"]
    result["maintenance_issues"] = health["issues"]
    if not health["healthy"]:
        issues.append("live_maintenance_not_healthy")
    result["ready"] = not issues
    return result
