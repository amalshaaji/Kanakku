"""Current purchase/stock state and dated operation postings; no valuation claims."""

from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db.models import (
    Case,
    Count,
    DateTimeField,
    DecimalField,
    F,
    OuterRef,
    Q,
    Subquery,
    Sum,
    When,
)
from django.db.models.functions import Coalesce, TruncDate

from apps.inventory.models import GoodsReceiptLine, StockBalance, StockMovement
from apps.purchasing.models import PurchaseOrder, PurchaseOrderLine
from apps.reports.financial import in_period
from apps.reports.stock_aging import stock_aging_report

QUANTITY = DecimalField(max_digits=18, decimal_places=4)
MONEY = DecimalField(max_digits=18, decimal_places=2)


def operations_report(tenant, filters):
    orders = in_period(
        PurchaseOrder.objects.filter(tenant=tenant), "order_date", filters
    )
    summary = orders.aggregate(
        draft_count=Count("pk", filter=Q(status="draft")),
        issued_count=Count("pk", filter=Q(status="issued")),
        cancelled_count=Count("pk", filter=Q(status="cancelled")),
        issued_value=Coalesce(
            Sum("total", filter=Q(status="issued")), Decimal("0.00"), output_field=MONEY
        ),
    )
    supplier_totals = (
        orders.filter(status="issued")
        .values("supplier_id", "supplier__name", "supplier__company_name")
        .annotate(order_count=Count("pk"), order_value=Sum("total"))
        .order_by("-order_value", "supplier_id")
    )
    received = (
        GoodsReceiptLine.objects.filter(
            order_line_id=OuterRef("pk"),
            receipt__tenant=tenant,
            receipt__reversed_at__isnull=True,
        )
        .values("order_line_id")
        .annotate(total=Sum("quantity"))
        .values("total")
    )
    outstanding = (
        PurchaseOrderLine.objects.filter(
            order__in=orders.filter(status="issued"), item__kind="product"
        )
        .select_related("order")
        .annotate(
            received_quantity=Coalesce(
                Subquery(received[:1], output_field=QUANTITY),
                Decimal("0"),
                output_field=QUANTITY,
            )
        )
        .annotate(remaining_quantity=F("quantity") - F("received_quantity"))
        .filter(remaining_quantity__gt=0)
        .order_by("order__order_date", "order__number", "position")
    )
    stocks = StockBalance.objects.filter(tenant=tenant).select_related(
        "warehouse", "item"
    )
    movements = (
        StockMovement.objects.filter(tenant=tenant)
        .select_related(
            "warehouse",
            "receipt_line__receipt",
            "transfer",
            "adjustment",
            "dispatch_line__dispatch",
        )
        .annotate(
            posted_at=Case(
                When(kind="reversal", then=F("receipt_line__receipt__reversed_at")),
                When(transfer__isnull=False, then=F("transfer__created_at")),
                When(adjustment__isnull=False, then=F("adjustment__created_at")),
                When(
                    kind="dispatch_reverse",
                    then=F("dispatch_line__dispatch__reversal__created_at"),
                ),
                When(
                    dispatch_line__isnull=False,
                    then=F("dispatch_line__dispatch__created_at"),
                ),
                default=F("receipt_line__receipt__created_at"),
                output_field=DateTimeField(),
            )
        )
        .annotate(
            business_date=TruncDate("posted_at", tzinfo=ZoneInfo(tenant.timezone))
        )
    )
    movements = in_period(movements, "business_date", filters)
    wh = filters.get("warehouse")
    if wh:
        stocks = stocks.filter(warehouse=wh)
        movements = movements.filter(warehouse=wh)
    low = Q(
        warehouse__active=True,
        item__active=True,
        reorder_point__gt=0,
        quantity__lte=F("reorder_point"),
    )
    valuation_summary = stocks.aggregate(
        valued_inventory=Sum("inventory_value"),
        unvalued_positions=Count(
            "pk", filter=Q(quantity__gt=0, inventory_value__isnull=True)
        ),
    )
    return {
        "summary": summary,
        "supplier_totals": supplier_totals,
        "orders": orders.order_by("-order_date", "-id"),
        "outstanding": outstanding,
        "outstanding_units": outstanding.order_by()
        .values("unit")
        .annotate(quantity=Sum("remaining_quantity"))
        .order_by("unit"),
        "stocks": stocks.order_by("warehouse__code", "item__name", "id"),
        "stock_aging": stock_aging_report(tenant, warehouse=wh),
        "stock_valuation": stocks.order_by("warehouse__code", "item__name", "id"),
        "valuation_summary": valuation_summary,
        "stock_units": stocks.order_by()
        .values("unit")
        .annotate(quantity=Sum("quantity"))
        .order_by("unit"),
        "low_count": stocks.filter(low).count(),
        "movement_totals": movements.order_by()
        .values("kind", "unit")
        .annotate(quantity=Sum("quantity"), entries=Count("pk"))
        .order_by("kind", "unit"),
        "movements": movements.order_by("-posted_at", "-id"),
    }
