"""Fast counter checkout, posted through the existing invoice and stock ledgers."""

import json
import uuid
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import redirect, render

from apps.catalog.models import CatalogItem
from apps.customers.models import Customer
from apps.inventory.dispatches import dispatch_goods
from apps.inventory.models import Warehouse
from apps.payments.models import Payment
from apps.payments.services import record_payment
from apps.sales.forms import StyledForm
from apps.sales.models import Invoice, SellerProfile
from apps.sales.services import issue_invoice, save_draft, today_for
from apps.sales.validation import STATE_CHOICES
from apps.tenants.permissions import membership_has_permission


class QuickSaleForm(StyledForm):
    customer = forms.ModelChoiceField(queryset=Customer.objects.none())
    buyer_state = forms.ChoiceField(choices=STATE_CHOICES)
    place_of_supply = forms.ChoiceField(choices=STATE_CHOICES)
    delivery_address = forms.CharField(max_length=1000, widget=forms.Textarea)
    warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.none(), required=False
    )
    payment_method = forms.ChoiceField(choices=Payment.Method.choices)
    payment_reference = forms.CharField(max_length=200, required=False)
    cart = forms.CharField(widget=forms.HiddenInput)
    supported_supply = forms.BooleanField(
        label="This is an ordinary domestic supply",
        help_text="Special GST cases are not supported by this checkout.",
    )
    draft_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)
    issue_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)
    payment_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)
    dispatch_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = Customer.objects.filter(
            tenant=tenant,
            status=Customer.Status.ACTIVE,
            country="IN",
        ).exclude(billing_address="")
        self.fields["customer"].label_from_instance = str
        self.fields["warehouse"].queryset = Warehouse.objects.filter(
            tenant=tenant, active=True
        )
        self.fields["customer"].label = "Customer"
        self.fields["buyer_state"].label = "Buyer state"
        self.fields["place_of_supply"].label = "Place of supply"
        self.fields["delivery_address"].label = "Billing / delivery address"
        self.fields["warehouse"].label = "Stock location"
        self.fields["payment_method"].label = "Payment method"
        self.fields["payment_reference"].label = "Payment note (optional)"

    def clean_cart(self):
        try:
            rows = json.loads(self.cleaned_data["cart"])
        except (TypeError, ValueError) as error:
            raise forms.ValidationError("Add at least one item to the sale.") from error
        if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
            raise forms.ValidationError("Add between 1 and 100 items.")
        clean_rows, seen = [], set()
        for row in rows:
            if not isinstance(row, dict):
                raise forms.ValidationError("One of the sale items is invalid.")
            try:
                item_id = uuid.UUID(str(row.get("item_id")))
                quantity = Decimal(str(row.get("quantity")))
            except (ValueError, TypeError, ArithmeticError) as error:
                raise forms.ValidationError("Check the item and quantity.") from error
            if item_id in seen:
                raise forms.ValidationError("Each item can appear once in the cart.")
            if not quantity.is_finite() or quantity <= 0:
                raise forms.ValidationError("Item quantities must be above zero.")
            seen.add(item_id)
            clean_rows.append(
                {
                    "item_id": str(item_id),
                    "quantity": str(quantity),
                    "unit_price": "",
                    "discount": "0",
                }
            )
        return clean_rows


@transaction.atomic
def _complete_sale(*, request, form, profile):
    tenant = request.tenant
    customer = form.cleaned_data["customer"]
    today = today_for(tenant)
    place = form.cleaned_data["place_of_supply"]
    supply_type = "intra_state" if place == profile.state_code else "inter_state"
    invoice = save_draft(
        tenant=tenant,
        actor=request.user,
        data={
            "customer_id": customer.pk,
            "issue_date": today,
            "due_date": today,
            "buyer_gstin": "",
            "buyer_state": form.cleaned_data["buyer_state"],
            "place_of_supply": place,
            "supply_type": supply_type,
            "delivery_address": form.cleaned_data["delivery_address"],
            "notes": "Counter sale",
            "reason": "",
            "supported_supply": form.cleaned_data["supported_supply"],
            "kind": Invoice.Kind.INVOICE,
            "parent_id": None,
        },
        lines=form.cleaned_data["cart"],
        key=form.cleaned_data["draft_key"],
        correlation_id=request.request_id,
    )
    invoice = issue_invoice(
        tenant=tenant,
        actor=request.user,
        invoice_id=invoice.pk,
        revision=invoice.revision,
        key=form.cleaned_data["issue_key"],
        correlation_id=request.request_id,
    )
    record_payment(
        tenant=tenant,
        actor=request.user,
        invoice_id=invoice.pk,
        values={
            "amount": invoice.total,
            "date": today,
            "method": form.cleaned_data["payment_method"],
            "reference": form.cleaned_data["payment_reference"],
        },
        key=form.cleaned_data["payment_key"],
        correlation_id=request.request_id,
    )
    product_lines = list(
        invoice.lines.filter(item__kind=CatalogItem.Kind.PRODUCT).select_related(
            "item"
        )
    )
    if product_lines:
        if not membership_has_permission(request.tenant_membership, "inventory.manage"):
            raise PermissionDenied
        warehouse = form.cleaned_data["warehouse"]
        if warehouse is None:
            raise ValidationError("Choose a stock location for this sale.")
        dispatch_goods(
            tenant=tenant,
            actor=request.user,
            invoice_id=invoice.pk,
            warehouse_id=warehouse.pk,
            dispatched_on=today,
            reference=f"POS-{invoice.number}",
            goods_dispatched=True,
            lines=[
                {
                    "invoice_line_id": str(line.pk),
                    "quantity": str(line.quantity),
                }
                for line in product_lines
            ],
            key=form.cleaned_data["dispatch_key"],
            notes="Counter sale",
            correlation_id=request.request_id,
        )
    return invoice


@login_required
def quick_sale(request):
    membership = request.tenant_membership
    required = ("invoices.manage", "invoices.issue", "payments.record")
    if not all(membership_has_permission(membership, perm) for perm in required):
        raise PermissionDenied
    profile = SellerProfile.objects.filter(tenant=request.tenant).first()
    if profile is None:
        messages.info(request, "Add your business invoice details before checkout.")
        return redirect("sales:settings")
    today = today_for(request.tenant)
    form = QuickSaleForm(
        request.POST or None,
        tenant=request.tenant,
        initial={
            "buyer_state": profile.state_code,
            "place_of_supply": profile.state_code,
            "supported_supply": True,
            "payment_method": Payment.Method.CASH,
        },
    )
    items = CatalogItem.objects.filter(
        tenant=request.tenant,
        active=True,
        price__isnull=False,
        hsn_sac__gt="",
        tax_treatment__isnull=False,
        tax_rate__isnull=False,
    ).order_by("name")
    warehouses = list(form.fields["warehouse"].queryset)
    can_manage_stock = membership_has_permission(membership, "inventory.manage")
    if not warehouses or not can_manage_stock:
        items = items.filter(kind=CatalogItem.Kind.SERVICE)
    if request.method == "POST" and form.is_valid():
        try:
            invoice = _complete_sale(request=request, form=form, profile=profile)
        except ValidationError as error:
            form.add_error(None, error.messages)
        else:
            messages.success(
                request, "Sale completed. Payment and stock were recorded."
            )
            return redirect("sales:detail", invoice_id=invoice.pk)
    return render(
        request,
        "sales/quick_sale.html",
        {
            "form": form,
            "items": items,
            "today": today,
            "warehouses": warehouses,
            "can_manage_stock": can_manage_stock,
            "customer_options": [
                {
                    "id": str(customer.pk),
                    "name": str(customer),
                    "address": customer.billing_address,
                }
                for customer in form.fields["customer"].queryset
            ],
        },
    )
