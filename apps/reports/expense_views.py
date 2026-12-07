from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from apps.audit.models import AuditEvent
from apps.reports.expense_forms import OperatingExpenseForm
from apps.reports.forms import ReportPeriodForm
from apps.reports.models import OperatingExpense
from apps.reports.permissions import tenant_permission_required
from apps.reports.profitability import profitability_report
from apps.sales.selectors import MONEY, ZERO
from apps.sales.services import require_financial_permission
from apps.tenants.permissions import membership_has_permission


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("reports.view")
@transaction.atomic
def net_profit_report(request):
    tenant = require_financial_permission(
        tenant=request.tenant, actor=request.user, permission="reports.view"
    )
    period_form = ReportPeriodForm(request.GET or None)
    period_valid = period_form.is_valid()
    period = period_form.cleaned_data if period_valid else {}
    can_manage_expenses = membership_has_permission(
        request.tenant_membership, "expenses.manage"
    )
    expense_form = OperatingExpenseForm(
        request.POST if request.method == "POST" else None,
        initial={"date": timezone.localdate()},
    )
    if request.method == "POST":
        if not can_manage_expenses:
            raise PermissionDenied
        if expense_form.is_valid():
            expense = expense_form.save(commit=False)
            expense.tenant = tenant
            expense.created_by = request.user
            expense.save()
            AuditEvent.objects.create(
                tenant=tenant,
                actor=request.user,
                action="expense.recorded",
                entity_type="operating_expense",
                entity_id=expense.pk,
                metadata={"category": expense.category, "amount": str(expense.amount)},
            )
            messages.success(request, "Expense recorded.")
            query = request.GET.urlencode()
            return HttpResponseRedirect(
                reverse("reports:net_profit") + (f"?{query}" if query else "")
            )

    context = {
        "period_form": period_form,
        "expense_form": expense_form,
        "can_manage_expenses": can_manage_expenses,
        "filter_query": urlencode(period_form.data),
    }
    if period_valid:
        report = profitability_report(tenant, period)
        expenses = OperatingExpense.objects.filter(tenant=tenant)
        for key, lookup in (("start", "gte"), ("end", "lte")):
            if period.get(key):
                expenses = expenses.filter(**{f"date__{lookup}": period[key]})
        expense_total = expenses.aggregate(
            total=Coalesce(Sum("amount"), ZERO, output_field=MONEY)
        )["total"]
        summary = report["summary"]
        complete = summary["incomplete_lines"] == 0
        gross_profit = summary["covered_margin"] or ZERO
        context.update(
            summary=summary,
            expenses=expenses.select_related("created_by")[:100],
            expense_total=expense_total,
            gross_profit=gross_profit,
            estimated_net_profit=(gross_profit - expense_total if complete else None),
            costs_complete=complete,
        )
    response = render(
        request,
        "reports/net_profit.html",
        context,
        status=200 if period_valid else 400,
    )
    response["Cache-Control"] = "private, no-store"
    return response
