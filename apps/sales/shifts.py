"""Cashier payment summaries for a workspace-local shift window."""

from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django import forms
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Sum
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from apps.catalog.permissions import tenant_permission_required
from apps.payments.models import Payment, PaymentReversal
from apps.sales.forms import StyledForm
from apps.sales.services import today_for


class ShiftSummaryForm(StyledForm):
    day = forms.DateField(
        label="Shift start date", widget=forms.DateInput(attrs={"type": "date"})
    )
    start = forms.TimeField(
        label="Start time",
        required=False,
        widget=forms.TimeInput(attrs={"type": "time"}),
    )
    end = forms.TimeField(
        label="End time", required=False, widget=forms.TimeInput(attrs={"type": "time"})
    )
    opening_cash = forms.DecimalField(
        label="Opening cash (INR)",
        max_digits=18,
        decimal_places=2,
        min_value=0,
        required=False,
    )
    counted_cash = forms.DecimalField(
        label="Cash counted (INR)",
        max_digits=18,
        decimal_places=2,
        min_value=0,
        required=False,
    )

    def clean(self):
        data = super().clean()
        if (data.get("start") is None) != (data.get("end") is None):
            self.add_error(
                "end", "Enter both times, or leave both blank for the full day."
            )
        if data.get("start") is not None and data["start"] == data.get("end"):
            self.add_error("end", "Choose a different end time.")
        return data


def summarize_shift(*, tenant, cashier, data):
    zone = ZoneInfo(tenant.timezone)
    day = data["day"]
    start = datetime.combine(day, data["start"] or time.min, zone)
    end_time = data["end"] or time.min
    end = datetime.combine(day, end_time, zone)
    if end <= start:
        end += timedelta(days=1)

    recorded = {
        "tenant": tenant,
        "created_by": cashier,
        "created_at__gte": start,
        "created_at__lt": end,
    }
    payments = {
        row["method"]: row
        for row in Payment.objects.filter(**recorded)
        .order_by()
        .values("method")
        .annotate(amount=Sum("amount"), count=Count("pk"))
    }
    reversals = {
        row["payment__method"]: row["amount"]
        for row in PaymentReversal.objects.filter(**recorded)
        .order_by()
        .values("payment__method")
        .annotate(amount=Sum("payment__amount"))
    }
    rows = []
    for method, label in Payment.Method.choices:
        row = payments.get(method, {})
        collected = row.get("amount", Decimal(0))
        reversed_amount = reversals.get(method, Decimal(0))
        rows.append(
            {
                "label": label,
                "count": row.get("count", 0),
                "collected": collected,
                "reversed": reversed_amount,
                "net": collected - reversed_amount,
            }
        )
    cash = payments.get(Payment.Method.CASH, {}).get("amount", Decimal(0))
    expected = (
        (data["opening_cash"] or Decimal(0))
        + cash
        - reversals.get(Payment.Method.CASH, Decimal(0))
    )
    counted = data["counted_cash"]
    return {
        "start": start,
        "end": end,
        "rows": rows,
        "expected": expected,
        "counted": counted,
        "difference": counted - expected if counted is not None else None,
    }


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("payments.record")
def shift_summary(request):
    form = ShiftSummaryForm(
        request.POST if request.method == "POST" else {"day": today_for(request.tenant)}
    )
    summary = (
        summarize_shift(
            tenant=request.tenant, cashier=request.user, data=form.cleaned_data
        )
        if form.is_valid()
        else None
    )
    return render(
        request, "sales/shift_summary.html", {"form": form, "summary": summary}
    )
