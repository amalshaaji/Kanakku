"""Tenant-serialized stock operations and immutable paired movement history."""

import re
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.audit.services import record_event
from apps.catalog.models import CatalogItem
from apps.inventory.models import (
    MAX_STOCK,
    GoodsReceipt,
    GoodsReceiptLine,
    StockAdjustment,
    StockBalance,
    StockMovement,
    StockTransfer,
    Warehouse,
)
from apps.purchasing.models import PurchaseOrder, PurchaseOrderLine
from apps.sales.services import (
    command_replay,
    finish_command,
    require_financial_permission,
    today_for,
)
from apps.sales.validation import exact_decimal


def text(value, label, maximum=1000, required=False):
    if (
        not isinstance(value, str)
        or len(value.strip()) > maximum
        or (required and not value.strip())
    ):
        raise ValidationError(f"Enter a valid {label} (up to {maximum} characters).")
    return value.strip()


def permission(tenant, actor):
    return require_financial_permission(
        tenant=tenant, actor=actor, permission="inventory.manage"
    )


def event(obj, actor, action, correlation_id):
    record_event(
        tenant=obj.tenant,
        actor=actor,
        action=action,
        entity_type=obj._meta.label_lower,
        entity_id=obj.pk,
        correlation_id=correlation_id,
    )


def finish(tenant, operation, key, fingerprint, obj):
    finish_command(
        tenant=tenant,
        operation=operation,
        key=key,
        fingerprint=fingerprint,
        response_id=obj.pk,
    )
    return obj


def warehouse(tenant, warehouse_id, active=True):
    query = Warehouse.objects.select_for_update().filter(tenant=tenant)
    if active:
        query = query.filter(active=True)
    return get_object_or_404(query, pk=warehouse_id)


def item_for_stock(tenant, item_id, active=False):
    item = get_object_or_404(
        CatalogItem.objects.select_for_update(), tenant=tenant, pk=item_id
    )
    if item.kind != "product" or not item.unit.strip() or (active and not item.active):
        raise ValidationError(
            "Choose a product with a defined unit. Restore archived products "
            "before new stock postings."
        )
    return item


def balance(tenant, wh, item):
    row, _ = StockBalance.objects.get_or_create(
        tenant=tenant, warehouse=wh, item=item, defaults={"unit": item.unit}
    )
    if row.unit != item.unit:
        raise ValidationError(
            "The item's unit differs from its stock history. Restore the "
            "original unit before posting."
        )
    return row


def change(row, quantity):
    result = row.quantity + quantity
    if result < 0:
        raise ValidationError("There is not enough stock in the source warehouse.")
    if result > Decimal(MAX_STOCK):
        raise ValidationError("The stock balance exceeds the supported limit.")
    row.quantity = result
    row.revision += 1
    row.save(update_fields=["quantity", "revision"])


def movement(tenant, wh, item, quantity, kind, actor, **source):
    return StockMovement.objects.create(
        tenant=tenant,
        warehouse=wh,
        item=item,
        item_name=item.name,
        unit=item.unit,
        quantity=quantity,
        kind=kind,
        created_by=actor,
        **source,
    )


@transaction.atomic
def save_warehouse(
    *, tenant, actor, values, key, warehouse_id=None, revision=None, correlation_id=""
):
    tenant = permission(tenant, actor)
    operation = "warehouse.update" if warehouse_id else "warehouse.create"
    key, fingerprint, replay = command_replay(
        tenant=tenant,
        operation=operation,
        key=key,
        payload={"values": values, "id": warehouse_id, "revision": revision},
    )
    if replay:
        return get_object_or_404(Warehouse, tenant=tenant, pk=replay)
    code = text(values.get("code", ""), "warehouse code", 32, True).upper()
    if not re.fullmatch(r"[A-Z0-9_-]{1,32}", code):
        raise ValidationError(
            "Warehouse codes use letters, digits, hyphens and underscores."
        )
    if (
        Warehouse.objects.filter(tenant=tenant, code=code)
        .exclude(pk=warehouse_id)
        .exists()
    ):
        raise ValidationError("This warehouse code is already used in this business.")
    obj = (
        warehouse(tenant, warehouse_id, active=False)
        if warehouse_id
        else Warehouse(tenant=tenant, created_by=actor)
    )
    if warehouse_id:
        if obj.revision != revision:
            raise ValidationError("Warehouse details changed. Reload before saving.")
        if obj.code != code and StockMovement.objects.filter(warehouse=obj).exists():
            raise ValidationError(
                "A warehouse code cannot change after stock has been posted."
            )
        obj.revision += 1
    active = values.get("active", True)
    if type(active) is not bool:
        raise ValidationError("Invalid warehouse status.")
    if (
        not active
        and StockBalance.objects.filter(
            tenant=tenant, warehouse=obj, quantity__gt=0
        ).exists()
    ):
        raise ValidationError("Transfer all stock out before archiving this warehouse.")
    obj.code = code
    obj.name = text(values.get("name", ""), "warehouse name", 100, True)
    obj.address = text(values.get("address", ""), "warehouse address")
    obj.active = active
    obj.save()
    event(obj, actor, "warehouse.saved", correlation_id)
    return finish(tenant, operation, key, fingerprint, obj)


@transaction.atomic
def receive_goods(
    *,
    tenant,
    actor,
    order_id,
    warehouse_id,
    received_on,
    reference,
    lines,
    key,
    notes="",
    correlation_id="",
):
    tenant = permission(tenant, actor)
    key, fingerprint, replay = command_replay(
        tenant=tenant,
        operation="stock.receive",
        key=key,
        payload={
            "order": order_id,
            "warehouse": warehouse_id,
            "date": received_on,
            "reference": reference,
            "lines": lines,
            "notes": notes,
        },
    )
    if replay:
        return get_object_or_404(GoodsReceipt, tenant=tenant, pk=replay)
    order = get_object_or_404(
        PurchaseOrder.objects.select_for_update(), tenant=tenant, pk=order_id
    )
    if order.status != "issued":
        raise ValidationError(
            "Goods can only be received against an issued purchase order."
        )
    wh = warehouse(tenant, warehouse_id)
    try:
        day = (
            received_on
            if type(received_on) is date
            else date.fromisoformat(str(received_on))
        )
    except (ValueError, TypeError) as error:
        raise ValidationError("Enter a valid receipt date.") from error
    if day < order.order_date or day > today_for(tenant):
        raise ValidationError(
            "Receipt date must be on or after the order date and no later than today."
        )
    ref = text(
        text(reference, "delivery reference", 100, True).upper(),
        "delivery reference",
        100,
        True,
    )
    if GoodsReceipt.objects.filter(tenant=tenant, order=order, reference=ref).exists():
        raise ValidationError(
            "This delivery reference was already recorded for this order, "
            "including reversed receipts."
        )
    if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
        raise ValidationError("Receive between 1 and 100 order lines.")
    prepared = []
    seen = set()
    for raw in lines:
        if not isinstance(raw, dict):
            raise ValidationError("Invalid receipt line.")
        if type(raw.get("order_line_id")) is not int or raw["order_line_id"] < 1:
            raise ValidationError("Choose a valid purchase order line.")
        line = get_object_or_404(
            PurchaseOrderLine.objects.select_for_update(),
            order=order,
            pk=raw.get("order_line_id"),
        )
        if line.pk in seen:
            raise ValidationError("Each order line can appear only once in a receipt.")
        seen.add(line.pk)
        item = item_for_stock(tenant, line.item_id, active=True)
        if line.unit != item.unit:
            raise ValidationError(
                "The product's unit must match the issued purchase order."
            )
        qty = exact_decimal(
            raw.get("quantity"), positive=True, maximum=Decimal("999999.9999")
        )
        received = GoodsReceiptLine.objects.filter(
            order_line=line, receipt__reversed_at__isnull=True
        ).aggregate(total=Sum("quantity"))["total"] or Decimal(0)
        if received + qty > line.quantity:
            raise ValidationError(
                f"Receipt exceeds the remaining quantity for {line.description}."
            )
        prepared.append((line, item, qty, balance(tenant, wh, item)))
    obj = GoodsReceipt.objects.create(
        tenant=tenant,
        order=order,
        warehouse=wh,
        reference=ref,
        received_on=day,
        notes=text(notes, "receipt notes"),
        created_by=actor,
    )
    for line, item, qty, row in prepared:
        receipt_line = GoodsReceiptLine.objects.create(
            receipt=obj, order_line=line, quantity=qty, unit=line.unit
        )
        # Multiple order lines may refer to the same product. Refresh the cached
        # balance.
        row.refresh_from_db()
        change(row, qty)
        movement(tenant, wh, item, qty, "receipt", actor, receipt_line=receipt_line)
    event(obj, actor, "stock.received", correlation_id)
    return finish(tenant, "stock.receive", key, fingerprint, obj)


@transaction.atomic
def reverse_receipt(*, tenant, actor, receipt_id, reason, key, correlation_id=""):
    tenant = permission(tenant, actor)
    key, fingerprint, replay = command_replay(
        tenant=tenant,
        operation="stock.reverse",
        key=key,
        payload={"receipt": receipt_id, "reason": reason},
    )
    if replay:
        return get_object_or_404(GoodsReceipt, tenant=tenant, pk=replay)
    obj = get_object_or_404(
        GoodsReceipt.objects.select_for_update(), tenant=tenant, pk=receipt_id
    )
    if obj.reversed_at:
        raise ValidationError("This receipt is already reversed.")
    reason = text(reason, "reversal reason", 1000, True)
    for line in obj.lines.select_related("order_line__item"):
        item = item_for_stock(tenant, line.order_line.item_id)
        row = balance(tenant, obj.warehouse, item)
        change(row, -line.quantity)
        movement(
            tenant,
            obj.warehouse,
            item,
            -line.quantity,
            "reversal",
            actor,
            receipt_line=line,
        )
    obj.reversed_at = timezone.now()
    obj.reversed_by = actor
    obj.reversal_reason = reason
    obj.save(update_fields=["reversed_at", "reversed_by", "reversal_reason"])
    event(obj, actor, "stock.receipt_reversed", correlation_id)
    return finish(tenant, "stock.reverse", key, fingerprint, obj)


@transaction.atomic
def transfer_stock(
    *,
    tenant,
    actor,
    source_id,
    destination_id,
    item_id,
    quantity,
    key,
    notes="",
    correlation_id="",
):
    tenant = permission(tenant, actor)
    key, fingerprint, replay = command_replay(
        tenant=tenant,
        operation="stock.transfer",
        key=key,
        payload={
            "source": source_id,
            "destination": destination_id,
            "item": item_id,
            "quantity": quantity,
            "notes": notes,
        },
    )
    if replay:
        return get_object_or_404(StockTransfer, tenant=tenant, pk=replay)
    source = warehouse(tenant, source_id)
    destination = warehouse(tenant, destination_id)
    if source.pk == destination.pk:
        raise ValidationError("Choose two different warehouses.")
    item = item_for_stock(tenant, item_id)
    qty = exact_decimal(quantity, maximum=Decimal(MAX_STOCK), positive=True)
    origin = balance(tenant, source, item)
    target = balance(tenant, destination, item)
    change(origin, -qty)
    change(target, qty)
    obj = StockTransfer.objects.create(
        tenant=tenant,
        source=source,
        destination=destination,
        item=item,
        item_name=item.name,
        unit=item.unit,
        quantity=qty,
        notes=text(notes, "transfer notes"),
        created_by=actor,
    )
    movement(tenant, source, item, -qty, "transfer_out", actor, transfer=obj)
    movement(tenant, destination, item, qty, "transfer_in", actor, transfer=obj)
    event(obj, actor, "stock.transferred", correlation_id)
    return finish(tenant, "stock.transfer", key, fingerprint, obj)


@transaction.atomic
def set_reorder_point(
    *, tenant, actor, warehouse_id, item_id, reorder_point, key, correlation_id=""
):
    tenant = permission(tenant, actor)
    key, fingerprint, replay = command_replay(
        tenant=tenant,
        operation="stock.reorder",
        key=key,
        payload={"warehouse": warehouse_id, "item": item_id, "point": reorder_point},
    )
    if replay:
        return get_object_or_404(StockBalance, tenant=tenant, pk=replay)
    wh = warehouse(tenant, warehouse_id)
    item = item_for_stock(tenant, item_id, active=True)
    row = balance(tenant, wh, item)
    row.reorder_point = exact_decimal(reorder_point, maximum=Decimal(MAX_STOCK))
    row.save(update_fields=["reorder_point"])
    event(row, actor, "stock.reorder_point_set", correlation_id)
    return finish(tenant, "stock.reorder", key, fingerprint, row)


@transaction.atomic
def adjust_stock(
    *,
    tenant,
    actor,
    warehouse_id,
    item_id,
    kind,
    quantity,
    reason,
    expected_revision,
    expected_quantity,
    expected_unit,
    key,
    correlation_id="",
):
    tenant = permission(tenant, actor)
    key, fingerprint, replay = command_replay(
        tenant=tenant,
        operation="stock.adjust",
        key=key,
        payload={
            "warehouse": warehouse_id,
            "item": item_id,
            "kind": kind,
            "quantity": quantity,
            "reason": reason,
            "revision": expected_revision,
            "before": expected_quantity,
            "unit": expected_unit,
        },
    )
    if replay:
        return get_object_or_404(StockAdjustment, tenant=tenant, pk=replay)
    if kind not in StockAdjustment.Kind.values:
        raise ValidationError("Choose opening stock or a stocktake.")
    wh = warehouse(tenant, warehouse_id)
    item = item_for_stock(tenant, item_id, active=True)
    if expected_unit != item.unit:
        raise ValidationError(
            "The product's unit changed since review. "
            "Start a new review before posting."
        )
    qty = exact_decimal(
        quantity, maximum=Decimal(MAX_STOCK), positive=kind == "opening"
    )
    before = exact_decimal(expected_quantity, maximum=Decimal(MAX_STOCK))
    reason = text(reason, "stock adjustment reason", 1000, True)
    row = balance(tenant, wh, item)
    if (
        type(expected_revision) is not int
        or expected_revision != row.revision
        or before != row.quantity
    ):
        raise ValidationError(
            "Stock changed since review. Start a new review before posting."
        )
    if kind == "opening" and (
        row.quantity != 0
        or StockMovement.objects.filter(tenant=tenant, warehouse=wh, item=item).exists()
        or StockAdjustment.objects.filter(
            tenant=tenant, warehouse=wh, item=item
        ).exists()
    ):
        raise ValidationError(
            "Opening stock is only available before any stock history for this "
            "product and warehouse. Use a stocktake to correct existing stock."
        )
    obj = StockAdjustment.objects.create(
        tenant=tenant,
        warehouse=wh,
        item=item,
        item_name=item.name,
        unit=item.unit,
        kind=kind,
        quantity_before=row.quantity,
        quantity_after=qty,
        reason=reason,
        created_by=actor,
    )
    change(row, obj.difference)
    if obj.difference:
        movement(tenant, wh, item, obj.difference, kind, actor, adjustment=obj)
    event(obj, actor, "stock." + kind, correlation_id)
    return finish(tenant, "stock.adjust", key, fingerprint, obj)
