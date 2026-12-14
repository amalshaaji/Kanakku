"""Period debit and credit totals derived from issued sales and receipts."""

from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.payments.models import Payment, PaymentReversal
from apps.purchasing.models import SupplierBill, SupplierPayment
from apps.reports.financial import in_period
from apps.reports.forms import ReportPeriodForm
from apps.reports.permissions import tenant_permission_required
from apps.sales.models import Invoice

ZERO = Decimal("0.00")
SALES_ACCOUNTS = {
    "taxable_total": "Sales revenue",
    "cgst": "Output CGST",
    "sgst": "Output SGST",
    "igst": "Output IGST",
}


def sales_ledger_totals(tenant, period):
    accounts = {
        label: [ZERO, ZERO]
        for label in (
            "Accounts receivable",
            *SALES_ACCOUNTS.values(),
            *(label for _, label in Payment.Method.choices),
        )
    }
    documents = in_period(
        Invoice.objects.filter(tenant=tenant, state=Invoice.State.ISSUED),
        "issue_date",
        period,
    )
    for row in (
        documents.order_by()
        .values("kind")
        .annotate(
            **{field + "_sum": Sum(field) for field in ("total", *SALES_ACCOUNTS)}
        )
    ):
        debit, credit = (1, 0) if row["kind"] == Invoice.Kind.CREDIT else (0, 1)
        accounts["Accounts receivable"][debit] += row["total_sum"]
        for field, label in SALES_ACCOUNTS.items():
            accounts[label][credit] += row[field + "_sum"]

    methods = dict(Payment.Method.choices)
    receipts = in_period(Payment.objects.filter(tenant=tenant), "date", period)
    for row in receipts.order_by().values("method").annotate(total=Sum("amount")):
        accounts[methods[row["method"]]][0] += row["total"]
        accounts["Accounts receivable"][1] += row["total"]
    reversals = in_period(PaymentReversal.objects.filter(tenant=tenant), "date", period)
    for row in (
        reversals.order_by()
        .values("payment__method")
        .annotate(total=Sum("payment__amount"))
    ):
        accounts["Accounts receivable"][0] += row["total"]
        accounts[methods[row["payment__method"]]][1] += row["total"]

    return {
        "rows": [(label, debit, credit) for label, (debit, credit) in accounts.items()],
        "debit_total": sum(amounts[0] for amounts in accounts.values()),
        "credit_total": sum(amounts[1] for amounts in accounts.values()),
    }


def supplier_ledger(tenant, period, query):
    bills = SupplierBill.objects.filter(supplier__tenant=tenant)
    payments = SupplierPayment.objects.filter(bill__supplier__tenant=tenant)
    bill_rows = in_period(bills, "bill_date", period)
    credits = payments.filter(kind=SupplierPayment.Kind.CREDIT)
    payments = payments.filter(kind=SupplierPayment.Kind.PAYMENT)
    payment_rows = in_period(payments, "paid_on", period)
    credit_rows = in_period(credits, "paid_on", period)
    end = period.get("end")
    start = period.get("start")

    def totals(rows, date_field, amount_field):
        return rows.aggregate(
            opening=Sum(
                amount_field,
                filter=Q(**{f"{date_field}__lt": start})
                if start
                else Q(pk__isnull=True),
                default=ZERO,
            ),
            closing=Sum(
                amount_field,
                filter=Q(**{f"{date_field}__lte": end}) if end else Q(),
                default=ZERO,
            ),
        )

    billed = totals(bills, "bill_date", "total")
    paid = totals(payments, "paid_on", "amount")
    credited = totals(credits, "paid_on", "amount")
    opening = billed["opening"] - paid["opening"] - credited["opening"]
    closing = billed["closing"] - paid["closing"] - credited["closing"]
    return {
        "opening": opening,
        "closing": closing,
        "billed": billed["closing"] - billed["opening"],
        "paid": paid["closing"] - paid["opening"],
        "credited": credited["closing"] - credited["opening"],
        "payable_debits": paid["closing"]
        - paid["opening"]
        + credited["closing"]
        - credited["opening"],
        "credits": Paginator(
            credit_rows.select_related("bill__supplier").order_by("-paid_on", "-pk"), 25
        ).get_page(query.get("credit_page")),
        "bills": Paginator(
            bill_rows.select_related("supplier").order_by("-bill_date", "-pk"), 25
        ).get_page(query.get("bpage")),
        "payments": Paginator(
            payment_rows.select_related("bill__supplier").order_by("-paid_on", "-pk"),
            25,
        ).get_page(query.get("spage")),
    }


@login_required
@require_GET
@tenant_permission_required("reports.view")
def general_ledger(request):
    form = ReportPeriodForm(request.GET)
    valid = form.is_valid()
    report = sales_ledger_totals(request.tenant, form.cleaned_data) if valid else None
    suppliers = (
        supplier_ledger(request.tenant, form.cleaned_data, request.GET)
        if valid
        else None
    )
    return render(
        request,
        "reports/general_ledger.html",
        {"form": form, "report": report, "suppliers": suppliers},
        status=200 if valid else 400,
    )
