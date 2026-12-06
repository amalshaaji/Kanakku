"""Current gross-margin estimates for a cohort of original issued invoices."""

from decimal import Decimal

from django.db.models import (
    BooleanField,
    Case,
    CharField,
    Count,
    DecimalField,
    F,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Sum,
    UUIDField,
    Value,
    When,
)
from django.db.models.functions import Coalesce

from apps.inventory.models import SalesDispatchLine, StockMovement
from apps.reports.financial import in_period
from apps.sales.models import InvoiceLine

MONEY = DecimalField(max_digits=32, decimal_places=2)
QUANTITY = DecimalField(max_digits=24, decimal_places=4)
ZERO = Decimal("0.00")
STATUS_LABELS = {
    "complete": "Costed and fully dispatched",
    "pending": "Awaiting full dispatch",
    "mismatch": "Dispatch exceeds net quantity",
    "unvalued": "Dispatch cost needs review",
    "service": "Service cost unavailable",
    "debit": "Debit-note cost unavailable",
}


def scalar(query, group, expression, output):
    total = query.order_by().values(group).annotate(result=expression).values("result")
    return Coalesce(
        Subquery(total[:1], output_field=output), Value(0), output_field=output
    )


def profitability_lines(tenant, filters):
    # Original invoice dates select the cohort. Issued corrections and dispatch
    # costs are its current lifetime state, even when posted outside that range.
    rows = InvoiceLine.objects.filter(
        Q(invoice__kind="invoice")
        | Q(
            invoice__kind="debit_note",
            invoice__parent__tenant=tenant,
            invoice__parent__state="issued",
            invoice__parent__kind="invoice",
        ),
        tenant=tenant,
        invoice__tenant=tenant,
        invoice__state="issued",
        item__tenant=tenant,
    ).annotate(
        root_id=Case(
            When(invoice__kind="invoice", then=F("invoice_id")),
            default=F("invoice__parent_id"),
            output_field=UUIDField(),
        ),
        root_issue_date=Case(
            When(invoice__kind="invoice", then=F("invoice__issue_date")),
            default=F("invoice__parent__issue_date"),
        ),
    )
    rows = in_period(rows, "root_issue_date", filters)
    if filters.get("customer"):
        rows = rows.filter(invoice__customer=filters["customer"])
    if filters.get("item"):
        rows = rows.filter(item=filters["item"])
    credits = InvoiceLine.objects.filter(
        tenant=tenant,
        invoice__tenant=tenant,
        invoice__state="issued",
        invoice__kind="credit_note",
        invoice__parent_id=OuterRef("root_id"),
        source_line_id=OuterRef("pk"),
    )
    dispatches = SalesDispatchLine.objects.filter(
        invoice_line_id=OuterRef("pk"),
        dispatch__tenant=tenant,
        dispatch__invoice_id=OuterRef("invoice_id"),
        dispatch__reversal__isnull=True,
    )
    movements = StockMovement.objects.filter(
        tenant=tenant,
        kind="dispatch",
        dispatch_line__invoice_line_id=OuterRef("pk"),
        dispatch_line__dispatch__tenant=tenant,
        dispatch_line__dispatch__invoice_id=OuterRef("invoice_id"),
        dispatch_line__dispatch__reversal__isnull=True,
        item_id=OuterRef("item_id"),
        unit=OuterRef("unit"),
        warehouse_id=F("dispatch_line__dispatch__warehouse_id"),
    )
    known = Q(value_delta__lte=0, unit_cost__isnull=False)
    rows = (
        rows.annotate(
            credit_quantity=scalar(
                credits, "source_line_id", Sum("quantity"), QUANTITY
            ),
            credit_revenue=scalar(
                credits, "source_line_id", Sum("taxable_amount"), MONEY
            ),
            dispatched_quantity=scalar(
                dispatches, "invoice_line_id", Sum("quantity"), QUANTITY
            ),
            dispatch_count=scalar(
                dispatches, "invoice_line_id", Count("pk"), IntegerField()
            ),
            movement_count=scalar(
                movements, "dispatch_line__invoice_line_id", Count("pk"), IntegerField()
            ),
            known_cost_count=scalar(
                movements,
                "dispatch_line__invoice_line_id",
                Count("pk", filter=known),
                IntegerField(),
            ),
            posted_quantity=scalar(
                movements, "dispatch_line__invoice_line_id", -Sum("quantity"), QUANTITY
            ),
            recorded_cost=scalar(
                movements,
                "dispatch_line__invoice_line_id",
                -Sum("value_delta", filter=known),
                MONEY,
            ),
        )
        .annotate(
            net_quantity=F("quantity") - F("credit_quantity"),
            net_revenue=F("taxable_amount") - F("credit_revenue"),
            cost_complete=Case(
                When(
                    dispatch_count=F("movement_count"),
                    known_cost_count=F("dispatch_count"),
                    posted_quantity=F("dispatched_quantity"),
                    then=Value(True),
                ),
                default=Value(False),
                output_field=BooleanField(),
            ),
        )
        .annotate(
            coverage=Case(
                When(item__kind="service", then=Value("service")),
                When(invoice__kind="debit_note", then=Value("debit")),
                When(cost_complete=False, then=Value("unvalued")),
                When(net_quantity__lt=0, then=Value("mismatch")),
                When(dispatched_quantity__gt=F("net_quantity"), then=Value("mismatch")),
                When(dispatched_quantity__lt=F("net_quantity"), then=Value("pending")),
                default=Value("complete"),
                output_field=CharField(),
            ),
            dispatch_cost=Case(
                When(cost_complete=True, then=F("recorded_cost")),
                default=Value(None),
                output_field=MONEY,
            ),
        )
        .annotate(
            gross_margin=Case(
                When(coverage="complete", then=F("net_revenue") - F("recorded_cost")),
                default=Value(None),
                output_field=MONEY,
            ),
        )
    )
    return rows.select_related("invoice", "invoice__parent", "item").order_by(
        "-root_issue_date",
        "root_id",
        "invoice__issued_at",
        "invoice_id",
        "position",
        "id",
    )


def profitability_report(tenant, filters):
    rows = profitability_lines(tenant, filters)
    complete = Q(coverage="complete")
    summary = rows.aggregate(
        total_revenue=Coalesce(Sum("net_revenue"), ZERO, output_field=MONEY),
        covered_revenue=Coalesce(
            Sum("net_revenue", filter=complete), ZERO, output_field=MONEY
        ),
        covered_cost=Coalesce(
            Sum("recorded_cost", filter=complete), ZERO, output_field=MONEY
        ),
        covered_margin=Sum("gross_margin", output_field=MONEY),
        covered_lines=Count("pk", filter=complete),
        incomplete_lines=Count("pk", filter=~complete),
        incomplete_revenue=Coalesce(
            Sum("net_revenue", filter=~complete), ZERO, output_field=MONEY
        ),
        line_count=Count("pk"),
    )
    summary["net_revenue"] = summary.pop("total_revenue")
    return {"lines": rows, "summary": summary}


def prepare_line(line):
    line.coverage_label = STATUS_LABELS[line.coverage]
    return line
