"""Transactional purchase order drafts, immutable issuance and cancellation."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext

from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.audit.services import record_event
from apps.catalog.models import CatalogItem
from apps.purchasing.models import (
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseOrderSequence,
    Supplier,
)
from apps.sales.services import (
    command_replay,
    finish_command,
    require_financial_permission,
)
from apps.sales.validation import exact_decimal

MAX_TOTAL = Decimal("9999999999999999.99")


def _date(value, optional=False):
    if optional and value in (None, ""):
        return None
    try:
        result = value if type(value) is date else date.fromisoformat(str(value))
    except (ValueError, TypeError) as error:
        raise ValidationError("Enter a valid order or delivery date.") from error
    return result


def _text(data, field, maximum):
    value = data.get(field, "")
    if not isinstance(value, str) or len(value.strip()) > maximum:
        raise ValidationError(f"Invalid {field.replace('_', ' ')}.")
    return value.strip()


def _event(order, actor, action, correlation_id):
    record_event(
        tenant=order.tenant,
        actor=actor,
        action=action,
        entity_type="purchase_order",
        entity_id=order.pk,
        correlation_id=correlation_id,
        metadata={
            "status": order.status,
            "number": order.number,
            "revision": order.revision,
        },
    )


@transaction.atomic
def save_order(
    *, tenant, actor, data, lines, key, order_id=None, revision=None, correlation_id=""
):
    tenant = require_financial_permission(
        tenant=tenant, actor=actor, permission="purchase_orders.manage"
    )
    if tenant.currency != "INR":
        raise ValidationError("Purchase orders currently support INR workspaces.")
    operation = "po.update" if order_id else "po.create"
    key, fingerprint, replay = command_replay(
        tenant=tenant,
        operation=operation,
        key=key,
        payload={
            "data": data,
            "lines": lines,
            "order_id": order_id,
            "revision": revision,
        },
    )
    if replay:
        return get_object_or_404(PurchaseOrder, tenant=tenant, pk=replay)
    if order_id:
        order = get_object_or_404(
            PurchaseOrder.objects.select_for_update(), tenant=tenant, pk=order_id
        )
        if order.status != "draft":
            raise ValidationError("Only draft purchase orders can be edited.")
        if order.revision != revision:
            raise ValidationError(
                "This draft changed in another session. Reload before saving."
            )
        order.revision += 1
    else:
        order = PurchaseOrder(tenant=tenant, created_by=actor)
    try:
        supplier = Supplier.objects.select_for_update().get(
            tenant=tenant, pk=data.get("supplier_id"), status="active"
        )
    except (Supplier.DoesNotExist, ValueError, ValidationError) as error:
        raise ValidationError(
            "Choose an active supplier from this business."
        ) from error
    order.supplier = supplier
    order.supplier_snapshot = {
        field: getattr(supplier, field)
        for field in ["name", "company_name", "email", "phone", "address", "country"]
    }
    order.order_date = _date(data.get("order_date"))
    order.expected_on = _date(data.get("expected_on"), optional=True)
    if order.expected_on and order.expected_on < order.order_date:
        raise ValidationError("Expected delivery cannot precede the order date.")
    for field, maximum in [
        ("reference", 100),
        ("delivery_address", 1000),
        ("notes", 1000),
    ]:
        setattr(order, field, _text(data, field, maximum))
    if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
        raise ValidationError("Add between 1 and 100 order lines.")
    prepared = []
    total = Decimal("0.00")
    for position, raw in enumerate(lines, 1):
        if not isinstance(raw, dict):
            raise ValidationError("Invalid order line.")
        try:
            item = CatalogItem.objects.select_for_update().get(
                tenant=tenant, pk=raw.get("item_id"), active=True
            )
        except (CatalogItem.DoesNotExist, ValueError, ValidationError) as error:
            raise ValidationError(
                "Choose active catalog items from this business."
            ) from error
        quantity = exact_decimal(
            raw.get("quantity"), maximum=Decimal("999999.9999"), positive=True
        )
        price = exact_decimal(raw.get("unit_price"))
        with localcontext() as context:
            context.prec = 48
            amount = (quantity * price).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        total += amount
        if total > MAX_TOTAL:
            raise ValidationError("The order total exceeds the supported limit.")
        prepared.append(
            PurchaseOrderLine(
                order=order,
                item=item,
                position=position,
                description=item.name,
                sku=item.sku or "",
                unit=item.unit,
                quantity=quantity,
                unit_price=price,
                total=amount,
            )
        )
    order.total = total
    order.updated_by = actor
    order.currency = tenant.currency
    order.save()
    order.lines.all().delete()
    PurchaseOrderLine.objects.bulk_create(prepared)
    _event(order, actor, "purchase_order.saved", correlation_id)
    finish_command(
        tenant=tenant,
        operation=operation,
        key=key,
        fingerprint=fingerprint,
        response_id=order.pk,
    )
    return order


@transaction.atomic
def transition_order(
    *, tenant, actor, order_id, action, key, revision, reason="", correlation_id=""
):
    tenant = require_financial_permission(
        tenant=tenant, actor=actor, permission="purchase_orders.manage"
    )
    if action not in {"issue", "cancel"}:
        raise ValidationError("Invalid purchase order action.")
    key, fingerprint, replay = command_replay(
        tenant=tenant,
        operation=f"po.{action}",
        key=key,
        payload={"order_id": order_id, "revision": revision, "reason": reason},
    )
    if replay:
        return get_object_or_404(PurchaseOrder, tenant=tenant, pk=replay)
    order = get_object_or_404(
        PurchaseOrder.objects.select_for_update(), tenant=tenant, pk=order_id
    )
    if order.revision != revision:
        raise ValidationError("The order changed. Reload before continuing.")
    if action == "issue":
        if order.status != "draft":
            raise ValidationError("Only draft orders can be issued.")
        if not Supplier.objects.filter(
            pk=order.supplier_id, tenant=tenant, status="active"
        ).exists():
            raise ValidationError("Restore the supplier before issuing this order.")
        lines = list(order.lines.select_related("item").select_for_update())
        if any(
            line.item.kind == "product"
            and (not line.unit.strip() or line.unit != line.item.unit)
            for line in lines
        ):
            raise ValidationError(
                "Set a unit for each product in Catalog, then edit and save "
                "this draft before issuing."
            )
        if not lines or any(
            line.item.tenant_id != tenant.pk or not line.item.active for line in lines
        ):
            raise ValidationError(
                "All order lines must reference active items in this business."
            )
        sequence, _ = PurchaseOrderSequence.objects.get_or_create(tenant=tenant)
        if sequence.next_number > 999999999:
            raise ValidationError("The purchase order number range is exhausted.")
        order.number = f"PO-{sequence.next_number:06d}"
        sequence.next_number += 1
        sequence.save(update_fields=["next_number"])
        order.status = "issued"
        order.issued_at = timezone.now()
    else:
        if order.status not in {"draft", "issued"}:
            raise ValidationError("This order is already cancelled.")
        reason = _text({"reason": reason}, "reason", 1000)
        if not reason:
            raise ValidationError("Enter a cancellation reason.")
        order.status = "cancelled"
        order.cancelled_at = timezone.now()
        order.cancellation_reason = reason
    order.revision += 1
    order.updated_by = actor
    order.save()
    _event(
        order,
        actor,
        f"purchase_order.{action}d"
        if action == "issue"
        else "purchase_order.cancelled",
        correlation_id,
    )
    finish_command(
        tenant=tenant,
        operation=f"po.{action}",
        key=key,
        fingerprint=fingerprint,
        response_id=order.pk,
    )
    return order
