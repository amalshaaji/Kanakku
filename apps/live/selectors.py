from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db.models import DecimalField, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.payments.models import Payment, PaymentReversal
from apps.sales.models import Invoice
from apps.sales.selectors import with_balances

MONEY = DecimalField(max_digits=18, decimal_places=2)
ZERO = Value(Decimal("0.00"), output_field=MONEY)


def dashboard_snapshot(tenant):
    today = timezone.now().astimezone(ZoneInfo(tenant.timezone)).date()
    sales_rows = (
        Invoice.objects.filter(
            tenant=tenant, state=Invoice.State.ISSUED, issue_date=today
        )
        .values("kind")
        .annotate(value=Sum("total"))
    )
    sales = sum(
        (
            row["value"] if row["kind"] != Invoice.Kind.CREDIT else -row["value"]
            for row in sales_rows
        ),
        Decimal("0.00"),
    )
    received_today = Payment.objects.filter(tenant=tenant, date=today).aggregate(
        value=Coalesce(Sum("amount"), ZERO)
    )["value"]
    reversed_today = PaymentReversal.objects.filter(
        tenant=tenant, date=today
    ).aggregate(value=Coalesce(Sum("payment__amount"), ZERO))["value"]
    collected = received_today - reversed_today
    pending = with_balances(
        Invoice.objects.filter(
            tenant=tenant, state=Invoice.State.ISSUED, kind=Invoice.Kind.INVOICE
        )
    ).filter(outstanding_amount__gt=0)
    pending_totals = pending.aggregate(
        amount=Coalesce(Sum("outstanding_amount"), ZERO)
    )
    return {
        "date": today,
        "sales": sales,
        "collected": collected,
        "pending_amount": pending_totals["amount"],
        "pending_count": pending.count(),
    }
