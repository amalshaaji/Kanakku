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
from apps.billing.models import BillingPlan, PlanSelection, Subscription
from apps.billing.provider import BillingUnavailable, configured, webhooks_configured
from apps.billing.services import (
    accept_webhook,
    access_is_current,
    cancel_subscription,
    invoice_usage,
    require_billing_access,
    select_plan,
    start_checkout,
    team_usage,
    validate_plan_team_fit,
)
from apps.billing.standard import configured as standard_configured


@login_required
@require_GET
def after_login(request):
    if request.user.is_staff:
        return redirect("admin_portal:dashboard")
    if request.tenant is None:
        return redirect("tenants:create")
    if not settings.BILLING_ONBOARDING_ENABLED:
        return redirect("dashboard:index")
    if request.tenant_membership.role != "owner":
        return redirect("dashboard:index")
    subscription = (
        Subscription.objects.filter(tenant=request.tenant)
        .select_related("plan")
        .first()
    )
    if subscription:
        return redirect(
            "dashboard:index" if access_is_current(subscription) else "billing:review"
        )
    return redirect("billing:choose")


@login_required
@require_GET
def choose(request):
    if request.tenant is None:
        return redirect("tenants:create")
    require_billing_access(request.tenant, request.user, owner_only=True)
    if Subscription.objects.filter(tenant=request.tenant).exists():
        return redirect("billing:review")
    selection = (
        PlanSelection.objects.filter(tenant=request.tenant)
        .select_related("plan")
        .first()
    )
    return render(
        request,
        "billing/choose.html",
        {
            "plans": BillingPlan.objects.filter(
                Q(visible=True) | Q(published=True),
                mode=settings.RAZORPAY_MODE,
                name__in=("Basic", "Pro"),
            ).order_by("amount_paise", "pk"),
            "selection": selection,
            "checkout_configured": configured(),
            "test_mode": settings.RAZORPAY_MODE == "test",
        },
    )


@login_required
@require_POST
def save_selection(request):
    try:
        select_plan(
            tenant=request.tenant,
            actor=request.user,
            plan_code=request.POST.get("plan", ""),
            request_id=request.request_id,
        )
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    return redirect("billing:review")


@login_required
@require_GET
def review(request):
    if request.tenant is None:
        return redirect("tenants:create")
    require_billing_access(request.tenant, request.user, owner_only=True)
    subscription = (
        Subscription.objects.filter(tenant=request.tenant)
        .select_related("plan")
        .first()
    )
    selection = (
        PlanSelection.objects.filter(tenant=request.tenant)
        .select_related("plan")
        .first()
    )
    plan = subscription.plan if subscription else selection.plan if selection else None
    if plan is None:
        return redirect("billing:choose")
    fit_error = ""
    try:
        validate_plan_team_fit(request.tenant, plan)
    except ValidationError as error:
        fit_error = " ".join(error.messages)
    eligible = not subscription or subscription.status == "created"
    return render(
        request,
        "billing/review.html",
        {
            "plan": plan,
            "subscription": subscription,
            "selection": selection,
            "can_checkout": bool(
                configured()
                and plan.published
                and plan.mode == settings.RAZORPAY_MODE
                and eligible
                and not fit_error
            ),
            "fit_error": fit_error,
            "test_mode": plan.mode == "test",
            "mode_mismatch": plan.mode != settings.RAZORPAY_MODE,
            "access_current": access_is_current(subscription),
            "standard_available": bool(
                standard_configured() and (plan.mode != "live" or plan.published)
            ),
        },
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
    require_billing_access(request.tenant, request.user, owner_only=True)
    subscription = (
        Subscription.objects.filter(tenant=request.tenant)
        .select_related("plan")
        .first()
    )
    selection = (
        PlanSelection.objects.filter(tenant=request.tenant)
        .select_related("plan")
        .first()
    )
    expected_plan = (
        subscription.plan if subscription else selection.plan if selection else None
    )
    if expected_plan is None:
        return redirect("billing:choose")
    if request.POST.get("plan") != expected_plan.code:
        return HttpResponseBadRequest("Review the selected plan before checkout.")
    try:
        url = start_checkout(
            tenant=request.tenant,
            actor=request.user,
            plan_code=request.POST.get("plan", ""),
            request_id=request.request_id,
            require_selection=True,
        )
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
        return redirect("billing:review")
    except BillingUnavailable:
        messages.error(
            request,
            "Checkout is unavailable or needs operator review. "
            "Do not submit another payment if you already authorised one.",
        )
        return redirect("billing:review")
    return HttpResponseRedirect(url)


@login_required
@require_GET
def cancellation_review(request):
    require_billing_access(request.tenant, request.user, owner_only=True)
    subscription = (
        Subscription.objects.filter(tenant=request.tenant)
        .select_related("plan")
        .first()
    )
    if subscription is None:
        return redirect("billing:overview")
    return render(
        request,
        "billing/cancel.html",
        {"subscription": subscription, "test_mode": subscription.plan.mode == "test"},
    )


@login_required
@require_POST
def cancel(request):
    import uuid

    require_billing_access(request.tenant, request.user, owner_only=True)
    try:
        subscription_id = uuid.UUID(request.POST.get("subscription", ""))
        cancel_subscription(
            tenant=request.tenant,
            actor=request.user,
            subscription_id=subscription_id,
            confirmed=request.POST.get("confirm") == "yes",
            request_id=request.request_id,
        )
    except (ValueError, ValidationError) as error:
        messages.error(
            request,
            " ".join(error.messages)
            if isinstance(error, ValidationError)
            else "Review the current subscription before cancelling.",
        )
    except BillingUnavailable:
        messages.error(
            request,
            "Cancellation could not be confirmed. It may need operator review; "
            "renewals are not confirmed stopped until verification succeeds.",
        )
    else:
        messages.success(request, "Renewals will stop at the end of your paid period.")
    return redirect("billing:overview")


@csrf_exempt
@require_POST
def webhook(request):
    if not webhooks_configured():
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
