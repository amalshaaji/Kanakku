from django import forms
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from apps.dashboard.models import DashboardPreference
from apps.inventory.models import StockBalance
from apps.reports.permissions import tenant_permission_required
from apps.reports.profitability import profitability_report
from apps.sales.selectors import financial_summary
from apps.sales.services import require_financial_permission

WIDGETS = (
    ("sales", "Sales and receivables"),
    ("stock", "Low stock"),
    ("margin", "Invoice gross margin"),
)
DEFAULT_WIDGETS = ("sales", "stock")


class DashboardForm(forms.Form):
    widgets = forms.MultipleChoiceField(
        choices=WIDGETS, widget=forms.CheckboxSelectMultiple, required=False
    )


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("reports.view")
def custom_dashboard(request):
    preferences = DashboardPreference.objects.filter(
        tenant=request.tenant, user=request.user
    )
    initial = preferences.values_list("widgets", flat=True).first()
    selected = DEFAULT_WIDGETS if initial is None else initial
    form = DashboardForm(
        request.POST if request.method == "POST" else None,
        initial={"widgets": selected},
    )
    if form.is_bound and form.is_valid():
        with transaction.atomic():
            require_financial_permission(
                tenant=request.tenant, actor=request.user, permission="reports.view"
            )
            preferences.update_or_create(
                tenant=request.tenant,
                user=request.user,
                defaults={"widgets": form.cleaned_data["widgets"]},
            )
        return redirect("dashboard:custom")

    context = {"form": form, "selected": selected}
    if "sales" in selected:
        context["sales"] = financial_summary(request.tenant)
    if "stock" in selected:
        context["low_stock"] = StockBalance.objects.filter(
            tenant=request.tenant,
            warehouse__tenant=request.tenant,
            item__tenant=request.tenant,
            warehouse__active=True,
            item__active=True,
            reorder_point__gt=0,
            quantity__lte=F("reorder_point"),
        ).count()
    if "margin" in selected:
        context["margin"] = profitability_report(request.tenant, {})["summary"]
    response = render(
        request, "dashboard/custom.html", context, status=400 if form.is_bound else 200
    )
    response["Cache-Control"] = "private, no-store"
    return response
