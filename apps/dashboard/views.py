from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Case, Count, F, Q, Sum, When
from django.db.models.functions import Coalesce, TruncDate
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.catalog.models import CatalogItem
from apps.customers.models import Customer
from apps.inventory.models import StockBalance
from apps.live.selectors import dashboard_snapshot
from apps.reports.expense_views import MONEY as REPORT_MONEY
from apps.reports.expense_views import ZERO as REPORT_ZERO
from apps.reports.models import OperatingExpense
from apps.reports.profitability import profitability_report
from apps.sales.models import Invoice
from apps.sales.selectors import financial_summary, with_balances
from apps.tenants.permissions import membership_has_permission


def home(request):
    if request.user.is_authenticated:
        return redirect("dashboard:index")
    return render(request, "pages/home.html")


@login_required
def dashboard(request):
    if request.tenant is None:
        return redirect("tenants:create")
    recent_invoices = with_balances(
        Invoice.objects.filter(
            tenant=request.tenant,
            state=Invoice.State.ISSUED,
            kind=Invoice.Kind.INVOICE,
        ).select_related("customer", "tenant")
    ).order_by("-issue_date", "-created_at")[:6]
    stock_positions = StockBalance.objects.filter(
        tenant=request.tenant,
        warehouse__active=True,
        item__active=True,
        item__kind="product",
    )
    stock_snapshot = stock_positions.aggregate(
        stocked_products=Count("item_id", distinct=True, filter=Q(quantity__gt=0)),
        low_positions=Count(
            "pk",
            filter=Q(
                quantity__gt=0,
                reorder_point__gt=0,
                quantity__lte=F("reorder_point"),
            ),
        ),
        out_positions=Count("pk", filter=Q(quantity=0)),
    )
    today = timezone.now().astimezone(timezone.get_current_timezone()).date()
    period_start = today.replace(day=1)
    profit_report = profitability_report(
        request.tenant, {"start": period_start, "end": today}
    )
    expense_total = OperatingExpense.objects.filter(
        tenant=request.tenant, date__gte=period_start, date__lte=today
    ).aggregate(total=Coalesce(Sum("amount"), REPORT_ZERO, output_field=REPORT_MONEY))[
        "total"
    ]
    profit_summary = profit_report["summary"]
    profit_complete = profit_summary["incomplete_lines"] == 0
    net_profit = (
        (profit_summary["covered_margin"] or 0) - expense_total
        if profit_complete
        else None
    )

    chart_start = today - timedelta(days=6)
    daily_sales_rows = (
        Invoice.objects.filter(
            tenant=request.tenant,
            state=Invoice.State.ISSUED,
            issue_date__gte=chart_start,
            issue_date__lte=today,
        )
        .annotate(
            net_total=Case(
                When(kind=Invoice.Kind.CREDIT, then=-F("total")),
                default=F("total"),
            )
        )
        .annotate(day=TruncDate("issue_date"))
        .values("day")
        .annotate(total=Sum("net_total"))
    )
    daily_sales = {row["day"]: row["total"] for row in daily_sales_rows}
    billing_chart = []
    for offset in range(7):
        day = chart_start + timedelta(days=offset)
        billing_chart.append({"date": day, "amount": daily_sales.get(day, 0)})
    billing_max = max((max(row["amount"], 0) for row in billing_chart), default=0)
    for row in billing_chart:
        row["height"] = (
            max(6, round(float(max(row["amount"], 0) / billing_max) * 100))
            if billing_max
            else 6
        )

    stock_chart = list(
        stock_positions.values("item__name", "unit")
        .annotate(quantity=Sum("quantity"))
        .filter(quantity__gt=0)
        .order_by("-quantity", "item__name")[:5]
    )
    stock_max = max((row["quantity"] for row in stock_chart), default=0)
    for row in stock_chart:
        row["height"] = (
            max(6, round(float(row["quantity"] / stock_max) * 100)) if stock_max else 6
        )
    return render(
        request,
        "pages/dashboard.html",
        {
            "financial_summary": financial_summary(request.tenant),
            "can_manage_team": membership_has_permission(
                request.tenant_membership, "team.manage"
            ),
            "can_manage_sales": membership_has_permission(
                request.tenant_membership, "invoices.manage"
            ),
            "can_manage_customers": membership_has_permission(
                request.tenant_membership, "customers.manage"
            ),
            "can_manage_catalog": membership_has_permission(
                request.tenant_membership, "catalog.manage"
            ),
            "customer_count": Customer.objects.filter(
                tenant=request.tenant, status=Customer.Status.ACTIVE
            ).count(),
            "catalog_count": CatalogItem.objects.filter(
                tenant=request.tenant, active=True
            ).count(),
            "today_snapshot": dashboard_snapshot(request.tenant),
            "recent_invoices": recent_invoices,
            "stock_snapshot": stock_snapshot,
            "net_profit": net_profit,
            "profit_costs_complete": profit_complete,
            "profit_incomplete_lines": profit_summary["incomplete_lines"],
            "profit_period_start": period_start,
            "profit_period_end": today,
            "billing_chart": billing_chart,
            "billing_chart_max": billing_max,
            "stock_chart": stock_chart,
        },
    )
