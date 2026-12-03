from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.billing.features import PLAN_COMPARISON
from apps.billing.models import BillingPlan, Subscription
from apps.billing.provider import BillingUnavailable, configured
from apps.billing.services import (
    accept_webhook,
    access_is_current,
    invoice_usage,
    require_billing_access,
    start_checkout,
    team_usage,
)


@login_required
@require_GET
def overview(request):
    require_billing_access(request.tenant, request.user)
    subscription = (
        Subscription.objects.filter(tenant=request.tenant)
        .select_related("plan")
        .first()
    )
    return render(
        request,
        "billing/overview.html",
        {
            "subscription": subscription,
            "plans": BillingPlan.objects.filter(
                Q(visible=True) | Q(published=True), mode=settings.RAZORPAY_MODE
            ).order_by("amount_paise", "pk"),
            "checkout_available": configured(),
            "test_mode": settings.RAZORPAY_MODE == "test",
            "enforced": settings.SUBSCRIPTIONS_ENFORCED,
            "access_current": access_is_current(subscription),
            "invoice_usage": invoice_usage(request.tenant),
            "team_usage": team_usage(request.tenant),
            "plan_comparison": PLAN_COMPARISON,
            "can_subscribe": request.tenant_membership.role == "owner",
        },
    )


@login_required
@require_POST
def checkout(request):
    try:
        url = start_checkout(
            tenant=request.tenant,
            actor=request.user,
            plan_code=request.POST.get("plan", ""),
            request_id=request.request_id,
        )
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
        return redirect("billing:overview")
    except BillingUnavailable:
        messages.error(
            request,
            "Checkout is unavailable or needs operator review. "
            "Do not submit another payment if you already authorised one.",
        )
        return redirect("billing:overview")
    return HttpResponseRedirect(url)


@csrf_exempt
@require_POST
def webhook(request):
    if not configured():
        return HttpResponse(status=503)
    try:
        if int(request.META.get("CONTENT_LENGTH") or 0) > 65536:
            return HttpResponse(status=413)
        body = request.body
        if len(body) > 65536:
            return HttpResponse(status=413)
        accept_webhook(
            body,
            request.headers.get("X-Razorpay-Signature", ""),
            request.headers.get("X-Razorpay-Event-Id", ""),
        )
    except PermissionDenied:
        return HttpResponse(status=403)
    except (ValidationError, ValueError):
        return HttpResponseBadRequest("Invalid billing event.")
    return HttpResponse(status=202)
