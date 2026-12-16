from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.audit.services import record_event
from apps.catalog.models import CatalogItem, StorefrontOrder
from apps.catalog.permissions import tenant_permission_required
from apps.inventory.dispatches import dispatch_goods, invoice_dispatch_lines
from apps.inventory.models import SalesDispatch, StockBalance, Warehouse
from apps.sales.forms import StyledForm
from apps.sales.models import Invoice
from apps.sales.services import require_financial_permission, today_for

Status = StorefrontOrder.Status


class WarehouseForm(StyledForm):
    warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.none())

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["warehouse"].queryset = Warehouse.objects.filter(
            tenant=tenant, active=True
        )


class FulfilmentForm(StyledForm):
    invoice_number = forms.CharField(max_length=32)
    goods_dispatched = forms.BooleanField(
        label="The goods have left the selected warehouse"
    )


def verify_stock(order, warehouse):
    lines = list(order.lines.select_related("item"))
    balances = {
        row.item_id: row
        for row in StockBalance.objects.filter(
            tenant=order.tenant,
            warehouse=warehouse,
            item_id__in=[line.item_id for line in lines],
        )
    }
    for line in lines:
        item = line.item
        balance = balances.get(line.item_id)
        if (
            item.tenant_id != order.tenant_id
            or not item.active
            or item.kind != CatalogItem.Kind.PRODUCT
            or not line.unit
            or item.unit != line.unit
        ):
            raise ValidationError(
                f"{line.name} is no longer available in the ordered unit."
            )
        if (
            balance is None
            or balance.unit != line.unit
            or balance.quantity < line.quantity
        ):
            raise ValidationError(
                f"Insufficient stock for {line.name} at the selected warehouse."
            )


@transaction.atomic
def review_order(request, order_id, action):
    tenant = require_financial_permission(
        tenant=request.tenant, actor=request.user, permission="inventory.manage"
    )
    order = get_object_or_404(
        StorefrontOrder.objects.select_for_update(), tenant=tenant, pk=order_id
    )
    if order.status != Status.PENDING:
        raise ValidationError("Only pending orders can be reviewed.")
    if action == "confirm":
        form = WarehouseForm(request.POST, tenant=tenant)
        if not form.is_valid():
            raise ValidationError("Select an active warehouse in this workspace.")
        warehouse = form.cleaned_data["warehouse"]
        verify_stock(order, warehouse)
        order.warehouse = warehouse
        order.status = Status.CONFIRMED
    else:
        order.status = Status.REJECTED
    order.reviewed_at = timezone.now()
    order.reviewed_by = request.user
    order.save(update_fields=["warehouse", "status", "reviewed_at", "reviewed_by"])
    record_event(
        tenant=tenant,
        actor=request.user,
        action=f"storefront.order_{order.status}",
        entity_type="storefront_order",
        entity_id=order.pk,
        correlation_id=request.request_id,
    )


@transaction.atomic
def fulfil_order(request, order_id):
    tenant = require_financial_permission(
        tenant=request.tenant, actor=request.user, permission="inventory.manage"
    )
    order = get_object_or_404(
        StorefrontOrder.objects.select_for_update(), tenant=tenant, pk=order_id
    )
    if order.status == Status.DISPATCHED:
        return
    if order.status != Status.CONFIRMED or not order.warehouse_id:
        raise ValidationError("Confirm this order before dispatching it.")
    form = FulfilmentForm(request.POST)
    if not form.is_valid():
        raise ValidationError(
            "Enter the issued invoice number and confirm the goods have left."
        )
    invoice = Invoice.objects.filter(
        tenant=tenant,
        state=Invoice.State.ISSUED,
        kind=Invoice.Kind.INVOICE,
        number=form.cleaned_data["invoice_number"],
        customer__email__iexact=order.email,
        delivery_address=order.address,
        currency=order.currency,
    ).first()
    if invoice is None:
        raise ValidationError(
            "Use an issued invoice with the order’s customer email "
            "and delivery address."
        )
    if SalesDispatch.objects.filter(tenant=tenant, invoice=invoice).exists():
        raise ValidationError("Choose an invoice with no previous dispatches.")
    expected = sorted(
        (line.item_id, line.unit, line.quantity, line.unit_price)
        for line in order.lines.all()
    )
    invoice_lines = list(invoice.lines.all())
    actual = sorted(
        (line.item_id, line.unit, line.quantity, line.unit_price)
        for line in invoice_lines
    )
    if expected != actual or any(line.discount for line in invoice_lines):
        raise ValidationError(
            "Invoice items, units, quantities and prices must match the order."
        )
    if any(
        line.remaining_quantity != line.quantity
        for line in invoice_dispatch_lines(invoice)
    ):
        raise ValidationError(
            "Use an invoice with its full original quantity available to dispatch."
        )
    order.dispatch = dispatch_goods(
        tenant=tenant,
        actor=request.user,
        invoice_id=invoice.pk,
        warehouse_id=order.warehouse_id,
        dispatched_on=today_for(tenant),
        reference=f"WEB-{order.pk}",
        goods_dispatched=True,
        key=order.pk,
        lines=[
            {"invoice_line_id": line.pk, "quantity": line.quantity}
            for line in invoice_lines
        ],
        correlation_id=request.request_id,
    )
    order.status = Status.DISPATCHED
    order.save(update_fields=["dispatch", "status"])


@login_required
@tenant_permission_required("inventory.manage")
@require_POST
def order_action(request, order_id):
    action = request.POST.get("action")
    try:
        if action in {"confirm", "reject"}:
            review_order(request, order_id, action)
        elif action == "dispatch":
            fulfil_order(request, order_id)
        else:
            raise ValidationError("Choose a valid order action.")
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    else:
        messages.success(request, "Order updated.")
    return redirect("catalog:order_detail", order_id=order_id)
