import csv
from datetime import UTC
from io import StringIO

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from apps.reports.forms import OperationsReportForm
from apps.reports.operations import operations_report
from apps.reports.permissions import tenant_permission_required
from apps.reports.views import MAX_EXPORT_ROWS, _safe_csv_cell
from apps.sales.services import require_financial_permission
from apps.tenants.permissions import membership_has_permission


@login_required
@require_GET
@tenant_permission_required("reports.view")
@transaction.atomic
def report_page(request):
    tenant = require_financial_permission(
        tenant=request.tenant, actor=request.user, permission="reports.view"
    )
    form = OperationsReportForm(request.GET, tenant=tenant)
    context = {
        "period_form": form,
        "generated_at": timezone.now(),
        "report_timezone": tenant.timezone,
    }
    valid = form.is_valid()
    if valid:
        report = operations_report(tenant, form.cleaned_data)
        context.update(report)
        for name, key in [
            ("orders", "opage"),
            ("outstanding", "lpage"),
            ("stocks", "spage"),
            ("stock_aging", "apage"),
            ("stock_valuation", "vpage"),
            ("movements", "mpage"),
            ("supplier_totals", "supage"),
        ]:
            context[name] = Paginator(report[name], 25).get_page(request.GET.get(key))
        context["can_export"] = membership_has_permission(
            request.tenant_membership, "reports.export"
        )
        context["filter_query"] = (
            form.data.urlencode() if hasattr(form.data, "urlencode") else ""
        )
    response = render(
        request, "reports/operations.html", context, status=200 if valid else 400
    )
    response["Cache-Control"] = "private, no-store"
    return response


def export_spec(kind, report):
    specs = {
        "purchase-orders": (
            "orders",
            (
                "number",
                "status",
                "supplier",
                "order_date",
                "expected_delivery",
                "currency",
                "total_before_tax",
            ),
            lambda row: (
                row.number or str(row),
                row.status,
                row.supplier_snapshot.get("company_name")
                or row.supplier_snapshot.get("name"),
                row.order_date,
                row.expected_on or "",
                row.currency,
                row.total,
            ),
        ),
        "outstanding-goods": (
            "outstanding",
            (
                "order",
                "supplier",
                "product",
                "ordered_quantity",
                "received_quantity",
                "remaining_quantity",
                "unit",
            ),
            lambda row: (
                row.order.number,
                row.order.supplier_snapshot.get("company_name")
                or row.order.supplier_snapshot.get("name"),
                row.description,
                row.quantity,
                row.received_quantity,
                row.remaining_quantity,
                row.unit,
            ),
        ),
        "stock-balances": (
            "stocks",
            (
                "warehouse_code",
                "product",
                "sku",
                "quantity",
                "unit",
                "reorder_point",
                "low_stock",
            ),
            lambda row: (
                row.warehouse.code,
                row.item.name,
                row.item.sku or "",
                row.quantity,
                row.unit,
                row.reorder_point,
                bool(
                    row.warehouse.active
                    and row.item.active
                    and row.reorder_point > 0
                    and row.quantity <= row.reorder_point
                ),
            ),
        ),
        "stock-aging": (
            "stock_aging",
            (
                "warehouse_code",
                "product",
                "age_bucket",
                "quantity",
                "unit",
                "reconciliation_required",
            ),
            lambda row: (
                row["warehouse"].code,
                row["item"].name,
                row["age_bucket"],
                row["quantity"],
                row["unit"],
                row["reconciliation_required"],
            ),
        ),
        "stock-valuation": (
            "stock_valuation",
            (
                "warehouse_code",
                "product",
                "quantity",
                "unit",
                "average_unit_cost_inr",
                "inventory_value_inr",
                "valuation_status",
            ),
            lambda row: (
                row.warehouse.code,
                row.item.name,
                row.quantity,
                row.unit,
                row.average_unit_cost if row.average_unit_cost is not None else "",
                row.inventory_value if row.inventory_value is not None else "",
                "valued" if row.inventory_value is not None else "unvalued",
            ),
        ),
        "stock-movements": (
            "movements",
            (
                "posted_at_utc",
                "business_date",
                "warehouse_code",
                "product_snapshot",
                "movement",
                "quantity",
                "unit",
                "document_id",
            ),
            lambda row: (
                row.posted_at.astimezone(UTC).isoformat(),
                row.business_date,
                row.warehouse.code,
                row.item_name,
                row.get_kind_display(),
                row.quantity,
                row.unit,
                row.transfer_id
                or row.adjustment_id
                or (
                    row.dispatch_line.dispatch_id
                    if row.dispatch_line_id
                    else row.receipt_line.receipt_id
                ),
            ),
        ),
    }
    if kind not in specs:
        raise Http404
    name, headers, values = specs[kind]
    return report[name], headers, values


@login_required
@require_GET
@tenant_permission_required("reports.export")
def export_report(request, kind):
    with transaction.atomic():
        tenant = require_financial_permission(
            tenant=request.tenant, actor=request.user, permission="reports.export"
        )
        form = OperationsReportForm(request.GET, tenant=tenant)
        if not form.is_valid():
            return HttpResponse("Invalid report dates or warehouse.", status=400)
        report = operations_report(tenant, form.cleaned_data)
        queryset, headers, row_values = export_spec(kind, report)
        rows = list(queryset[: MAX_EXPORT_ROWS + 1])
        if len(rows) > MAX_EXPORT_ROWS:
            return HttpResponse(
                "This export exceeds the 10,000 row limit. "
                "Narrow the filters and retry.",
                status=413,
            )
        generated = timezone.now().astimezone(UTC).isoformat()
        # Materialize bounded data while writers are locked. Release before download.
        values = [row_values(row) for row in rows]
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(("as_of_utc", *headers))
    for row in values:
        writer.writerow([_safe_csv_cell(value) for value in (generated, *row)])
    response = HttpResponse(output.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{kind}.csv"'
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
