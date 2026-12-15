"""Purchase order activity for a reporting period."""

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.purchasing.models import PurchaseOrder
from apps.reports.financial import in_period
from apps.reports.forms import ReportPeriodForm
from apps.reports.permissions import tenant_permission_required
from apps.reports.views import _export_csv
from apps.tenants.permissions import membership_has_permission


def ledger_orders(tenant, period):
    return (
        in_period(
            PurchaseOrder.objects.filter(tenant=tenant, issued_at__isnull=False),
            "order_date",
            period,
        )
        .select_related("supplier")
        .order_by("-order_date", "-pk")
    )


@login_required
@require_GET
@tenant_permission_required("reports.view")
def purchase_ledger(request):
    form = ReportPeriodForm(request.GET)
    context = {"period_form": form}
    if not form.is_valid():
        return render(request, "reports/purchase_ledger.html", context, status=400)
    orders = ledger_orders(request.tenant, form.cleaned_data)
    context.update(
        totals=orders.aggregate(
            issued=Sum(
                "total", filter=Q(status=PurchaseOrder.Status.ISSUED), default=0
            ),
            cancelled=Sum(
                "total", filter=Q(status=PurchaseOrder.Status.CANCELLED), default=0
            ),
        ),
        page_obj=Paginator(orders, 25).get_page(request.GET.get("page")),
        can_export=membership_has_permission(
            request.tenant_membership, "reports.export"
        ),
    )
    return render(request, "reports/purchase_ledger.html", context)


@login_required
@require_GET
@tenant_permission_required("reports.export")
def export_purchase_ledger(request):
    form = ReportPeriodForm(request.GET)
    if not form.is_valid():
        return HttpResponse("Invalid report dates.", status=400)
    return _export_csv(
        filename="purchase-ledger.csv",
        queryset=ledger_orders(request.tenant, form.cleaned_data),
        headers=(
            "Order",
            "Order date",
            "Supplier",
            "Status",
            "Currency",
            "Order total",
        ),
        row_values=lambda order: (
            order.number,
            order.order_date,
            order.supplier_snapshot.get("name", order.supplier.name),
            order.get_status_display(),
            order.currency,
            order.total,
        ),
    )
