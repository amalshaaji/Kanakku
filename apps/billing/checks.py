from django.conf import settings
from django.core.checks import Error, register

from apps.billing.provider import configured


@register()
def billing_configuration(app_configs, **kwargs):
    errors = []
    if settings.RAZORPAY_MODE not in {"test", "live"}:
        errors.append(Error("Choose a valid RAZORPAY_MODE.", id="billing.E001"))
    if settings.RAZORPAY_ENABLED and not configured():
        errors.append(
            Error(
                "Razorpay billing requires matching mode, API keys "
                "and webhook secrets.",
                id="billing.E002",
            )
        )
    if settings.SUBSCRIPTIONS_ENFORCED and not configured():
        errors.append(
            Error(
                "Subscription enforcement requires configured Razorpay verification.",
                id="billing.E003",
            )
        )
    return errors
