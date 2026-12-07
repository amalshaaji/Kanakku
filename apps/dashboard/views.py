from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, Q
from django.shortcuts import redirect, render

from apps.catalog.models import CatalogItem
from apps.customers.models import Customer
from apps.inventory.models import StockBalance
from apps.live.selectors import dashboard_snapshot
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
        ).select_related("customer")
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
        },
    )
