"""Record supplier liabilities and payments made outside the application."""

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import F, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from apps.audit.services import record_event
from apps.customers.permissions import tenant_permission_required
from apps.purchasing.models import Supplier, SupplierBill, SupplierPayment
from apps.sales.forms import StyledForm
from apps.sales.services import require_financial_permission, today_for
from apps.tenants.permissions import membership_has_permission


class BillForm(StyledForm, forms.ModelForm):
    class Meta:
        model = SupplierBill
        fields = ["supplier", "reference", "bill_date", "due_date", "total"]
        widgets = {
            "bill_date": forms.DateInput(attrs={"type": "date"}),
            "due_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = Supplier.objects.filter(
            tenant=tenant, status=Supplier.Status.ACTIVE
        )
        self.fields["reference"].label = "Supplier bill number"

    def clean(self):
        data = super().clean()
        if (
            data.get("bill_date")
            and data.get("due_date")
            and (data["due_date"] < data["bill_date"])
        ):
            self.add_error(
                "due_date", "The due date must be on or after the bill date."
            )
        if data.get("total") is not None and data["total"] <= 0:
            self.add_error("total", "Enter a positive bill total.")
        return data


class SupplierPaymentForm(StyledForm, forms.ModelForm):
    class Meta:
        model = SupplierPayment
        fields = ["reference", "paid_on", "amount"]
        widgets = {"paid_on": forms.DateInput(attrs={"type": "date"})}


def bills_for(tenant):
    return (
        SupplierBill.objects.filter(supplier__tenant=tenant)
        .select_related("supplier")
        .annotate(paid=Sum("payments__amount", default=0))
        .annotate(outstanding=F("total") - F("paid"))
    )


@login_required
@require_GET
@tenant_permission_required("suppliers.view")
def bill_list(request):
    bills = bills_for(request.tenant).order_by("-bill_date", "-pk")
    return render(
        request,
        "purchasing/bills.html",
        {
            "page_obj": Paginator(bills, 25).get_page(request.GET.get("page")),
            "can_manage": membership_has_permission(
                request.tenant_membership, "suppliers.manage"
            ),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("suppliers.manage")
def bill_create(request):
    form = BillForm(
        request.POST if request.method == "POST" else None, tenant=request.tenant
    )
    if form.is_valid():
        try:
            with transaction.atomic():
                require_financial_permission(
                    tenant=request.tenant,
                    actor=request.user,
                    permission="suppliers.manage",
                )
                bill = form.save(commit=False)
                bill.created_by = request.user
                bill.save()
                record_event(
                    tenant=request.tenant,
                    actor=request.user,
                    action="supplier_bill.recorded",
                    entity_type="supplier_bill",
                    entity_id=bill.pk,
                )
        except IntegrityError:
            form.add_error(
                "reference", "This supplier bill number is already recorded."
            )
        else:
            return redirect("purchasing:bill_detail", bill_id=bill.pk)
    return render(request, "purchasing/bill_form.html", {"form": form})


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("suppliers.view")
def bill_detail(request, bill_id):
    bill = get_object_or_404(bills_for(request.tenant), pk=bill_id)
    can_manage = membership_has_permission(
        request.tenant_membership, "suppliers.manage"
    )
    if request.method == "POST" and not can_manage:
        raise PermissionDenied
    is_credit = request.POST.get("kind") == SupplierPayment.Kind.CREDIT
    form = SupplierPaymentForm(
        request.POST if request.method == "POST" else None,
        initial={"paid_on": today_for(request.tenant)},
    )
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                require_financial_permission(
                    tenant=request.tenant,
                    actor=request.user,
                    permission="suppliers.manage",
                )
                bill = get_object_or_404(bills_for(request.tenant), pk=bill_id)
                payment = form.save(commit=False)
                if is_credit:
                    payment.kind = SupplierPayment.Kind.CREDIT
                if not bill.bill_date <= payment.paid_on <= today_for(request.tenant):
                    form.add_error(
                        "paid_on", "Use a date from the bill date through today."
                    )
                elif not 0 < payment.amount <= bill.outstanding:
                    form.add_error(
                        "amount",
                        "Enter a positive amount within the outstanding balance.",
                    )
                else:
                    payment.bill = bill
                    payment.created_by = request.user
                    payment.save()
                    record_event(
                        tenant=request.tenant,
                        actor=request.user,
                        action=(
                            "supplier_credit.recorded"
                            if is_credit
                            else "supplier_payment.recorded"
                        ),
                        entity_type="supplier_payment",
                        entity_id=payment.pk,
                    )
                    return redirect("purchasing:bill_detail", bill_id=bill.pk)
        except IntegrityError:
            form.add_error(
                "reference", "This reference is already recorded for the bill."
            )
    return render(
        request,
        "purchasing/bill_detail.html",
        {
            "bill": bill,
            "form": form,
            "can_manage": can_manage,
            "is_credit": is_credit,
            "payments": bill.payments.order_by("-paid_on", "-pk"),
        },
    )
