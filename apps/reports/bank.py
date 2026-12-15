"""Manual matching of statement rows to existing payment records."""

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from apps.audit.services import record_event
from apps.payments.models import Payment
from apps.purchasing.models import SupplierPayment
from apps.reports.models import BankMatch
from apps.reports.permissions import tenant_permission_required
from apps.sales.forms import StyledForm
from apps.sales.services import require_financial_permission, today_for


class ReceiptChoice(forms.ModelChoiceField):
    def label_from_instance(self, payment):
        return f"{payment.invoice.number} · {payment.date} · INR {payment.amount}"


class SupplierPaymentChoice(forms.ModelChoiceField):
    def label_from_instance(self, payment):
        return (
            f"{payment.bill.supplier.name} · {payment.reference} · INR {payment.amount}"
        )


class BankMatchForm(StyledForm, forms.ModelForm):
    customer_payment = ReceiptChoice(queryset=Payment.objects.none(), required=False)
    supplier_payment = SupplierPaymentChoice(
        queryset=SupplierPayment.objects.none(), required=False
    )

    class Meta:
        model = BankMatch
        fields = [
            "account_label",
            "reference",
            "statement_date",
            "amount",
            "customer_payment",
            "supplier_payment",
        ]
        labels = {
            "account_label": "Bank account label",
            "reference": "Statement reference",
        }
        help_texts = {
            "amount": "Use positive deposits and negative withdrawals."
        }
        widgets = {"statement_date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer_payment"].queryset = Payment.objects.filter(
            tenant=tenant,
            method__in=[Payment.Method.BANK, Payment.Method.UPI, Payment.Method.CARD],
            reversal__isnull=True,
            bankmatch__isnull=True,
        ).select_related("invoice")
        self.fields["supplier_payment"].queryset = SupplierPayment.objects.filter(
            bill__supplier__tenant=tenant,
            kind=SupplierPayment.Kind.PAYMENT,
            bankmatch__isnull=True,
        ).select_related("bill__supplier")
        self.tenant = tenant

    def clean(self):
        data = super().clean()
        receipt, payment = data.get("customer_payment"), data.get("supplier_payment")
        if bool(receipt) == bool(payment):
            raise forms.ValidationError("Choose exactly one payment record to match.")
        expected = receipt.amount if receipt else -payment.amount
        if data.get("amount") != expected:
            self.add_error(
                "amount", "The signed statement amount must match the payment."
            )
        statement_date = data.get("statement_date")
        if statement_date and statement_date > today_for(self.tenant):
            self.add_error(
                "statement_date", "Use a statement date no later than today."
            )
        return data


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("bank.reconcile")
def bank_reconciliation(request):
    tenant = request.tenant
    form = BankMatchForm(
        request.POST if request.method == "POST" else None, tenant=tenant
    )
    if request.method == "POST":
        try:
            with transaction.atomic():
                require_financial_permission(
                    tenant=tenant, actor=request.user, permission="bank.reconcile"
                )
                if form.is_valid():
                    match = form.save(commit=False)
                    match.tenant = tenant
                    match.created_by = request.user
                    match.save()
                    record_event(
                        tenant=tenant,
                        actor=request.user,
                        action="bank_match.recorded",
                        entity_type="bank_match",
                        entity_id=match.pk,
                    )
                    return redirect("reports:bank_reconciliation")
        except IntegrityError:
            form.add_error(
                None, "This statement reference or payment is already matched."
            )
    matches = (
        BankMatch.objects.filter(tenant=tenant)
        .select_related(
            "customer_payment__invoice",
            "customer_payment__reversal",
            "supplier_payment__bill",
        )
        .order_by("-statement_date", "-pk")
    )
    return render(
        request,
        "reports/bank_reconciliation.html",
        {
            "form": form,
            "page_obj": Paginator(matches, 25).get_page(request.GET.get("page")),
        },
    )
