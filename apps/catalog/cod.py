from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from apps.audit.services import record_event
from apps.catalog.models import StorefrontCOD, StorefrontOrder, StorefrontShipment
from apps.catalog.permissions import tenant_permission_required
from apps.sales.forms import StyledForm
from apps.sales.services import require_financial_permission


class CODForm(StyledForm):
    expected_amount = forms.DecimalField(
        label="Expected collection",
        max_digits=18,
        decimal_places=2,
        min_value=Decimal("0.01"),
    )
    remitted_amount = forms.DecimalField(
        label="Amount received",
        max_digits=18,
        decimal_places=2,
        min_value=0,
        required=False,
    )
    courier_fee = forms.DecimalField(
        label="Courier fees withheld",
        max_digits=18,
        decimal_places=2,
        min_value=0,
        required=False,
    )
    remittance_reference = forms.CharField(max_length=100, required=False)

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        data["courier_fee"] = data["courier_fee"] or Decimal("0.00")
        if data["remitted_amount"] is None:
            if data["courier_fee"] or data["remittance_reference"]:
                self.add_error("remitted_amount", "Enter the amount actually received.")
        elif not data["remittance_reference"]:
            self.add_error(
                "remittance_reference", "Enter the courier’s remittance reference."
            )
        return data


@login_required
@tenant_permission_required("invoices.manage")
@require_POST
def update_cod(request, order_id):
    form = CODForm(request.POST)
    if form.is_valid():
        try:
            save_cod(request, order_id, form.cleaned_data)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, "COD reconciliation saved.")
    else:
        messages.error(
            request,
            " ".join(
                f"{form.fields[field].label}: {error}"
                for field, errors in form.errors.items()
                for error in errors
            ),
        )
    return redirect("catalog:order_detail", order_id=order_id)


@transaction.atomic
def save_cod(request, order_id, values):
    tenant = require_financial_permission(
        tenant=request.tenant, actor=request.user, permission="invoices.manage"
    )
    order = get_object_or_404(
        StorefrontOrder.objects.select_for_update(), tenant=tenant, pk=order_id
    )
    shipment = StorefrontShipment.objects.filter(dispatch_id=order.dispatch_id).first()
    if order.status != StorefrontOrder.Status.DISPATCHED or shipment is None:
        raise ValidationError("Add courier tracking before recording COD amounts.")
    cod = StorefrontCOD.objects.filter(shipment=shipment).first()
    if cod and cod.remitted_amount is not None and values["remitted_amount"] is None:
        raise ValidationError(
            "Enter a corrected amount to update a recorded remittance."
        )
    before = {field: getattr(cod, field) for field in values} if cod else {}
    if before == values:
        return
    StorefrontCOD.objects.update_or_create(shipment=shipment, defaults=values)
    record_event(
        tenant=tenant,
        actor=request.user,
        action="storefront.cod_updated",
        entity_type="storefront_order",
        entity_id=order.pk,
        correlation_id=request.request_id,
        metadata={
            "previous": {key: str(value) for key, value in before.items()},
            "current": {key: str(value) for key, value in values.items()},
        },
    )
