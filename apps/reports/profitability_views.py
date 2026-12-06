import csv
from datetime import UTC
from io import StringIO

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from apps.reports.forms import ProfitabilityReportForm
from apps.reports.permissions import tenant_permission_required
from apps.reports.profitability import prepare_line, profitability_report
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
    form = ProfitabilityReportForm(request.GET, tenant=tenant)
    valid = form.is_valid()
    context = {"period_form": form, "generated_at": timezone.now()}
    if valid:
        report = profitability_report(tenant, form.cleaned_data)
        page = Paginator(report["lines"], 25).get_page(request.GET.get("gpage"))
        page.object_list = [prepare_line(line) for line in page.object_list]
        context.update(
            summary=report["summary"],
            page_obj=page,
            can_export=membership_has_permission(
                request.tenant_membership, "reports.export"
            ),
            filter_query=form.data.urlencode(),
        )
    response = render(
        request, "reports/profitability.html", context, status=200 if valid else 400
    )
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
@require_GET
@tenant_permission_required("reports.export")
def export_report(request):
    with transaction.atomic():
        tenant = require_financial_permission(
            tenant=request.tenant, actor=request.user, permission="reports.export"
        )
        form = ProfitabilityReportForm(request.GET, tenant=tenant)
        if not form.is_valid():
            return HttpResponse("Invalid report dates, customer or item.", status=400)
        rows = list(
            profitability_report(tenant, form.cleaned_data)["lines"][
                : MAX_EXPORT_ROWS + 1
            ]
        )
        if len(rows) > MAX_EXPORT_ROWS:
            return HttpResponse(
                "This export exceeds the 10,000 row limit. "
                "Narrow the filters and retry.",
                status=413,
            )
        generated = timezone.now().astimezone(UTC).isoformat()
        values = []
        for row in rows:
            prepare_line(row)
            root = row.invoice.parent if row.invoice.parent_id else row.invoice
            values.append(
                (
                    generated,
                    root.number,
                    root.issue_date,
                    row.invoice.number,
                    row.invoice.get_kind_display(),
                    row.position,
                    row.invoice.buyer_snapshot.get("name", ""),
                    row.description,
                    row.net_quantity,
                    row.unit,
                    row.net_revenue,
                    row.dispatched_quantity,
                    row.dispatch_cost if row.dispatch_cost is not None else "",
                    row.gross_margin if row.gross_margin is not None else "",
                    row.coverage_label,
                )
            )
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(
        (
            "as_of_utc",
            "original_invoice",
            "original_issue_date",
            "source_document",
            "document_kind",
            "line_position",
            "customer_snapshot",
            "item_snapshot",
            "net_quantity",
            "unit",
            "net_revenue_before_tax_inr",
            "current_dispatch_quantity",
            "current_dispatch_cost_inr",
            "gross_margin_estimate_inr",
            "coverage",
        )
    )
    for row in values:
        writer.writerow([_safe_csv_cell(value) for value in row])
    response = HttpResponse(output.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="invoice-gross-margin.csv"'
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
