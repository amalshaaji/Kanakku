"""FIFO quantity aging from immutable inventory movements.

This report describes how long recorded receipt quantities have remained in
stock. Opening stock and positive physical-count adjustments have unknown age;
they are kept in a separate bucket instead of being assigned a made-up date.
"""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db.models import Case, DateTimeField, F, IntegerField, When

from apps.inventory.models import StockBalance, StockMovement

ZERO = Decimal("0")
AGE_BUCKETS = ((0, 30, "0–30 days"), (31, 60, "31–60 days"), (61, 90, "61–90 days"))


def _age_bucket(origin_date, today):
    if origin_date is None:
        return "Unknown age"
    age = max(0, (today - origin_date).days)
    for low, high, label in AGE_BUCKETS:
        if low <= age <= high:
            return label
    return "Over 90 days"


def _consume(layers, quantity):
    """Remove FIFO quantities and return the exact layer portions consumed."""
    remaining = quantity
    consumed = []
    while remaining > ZERO and layers:
        layer = layers[0]
        portion = min(remaining, layer["quantity"])
        consumed.append({**layer, "quantity": portion})
        layer["quantity"] -= portion
        remaining -= portion
        if layer["quantity"] == ZERO:
            layers.pop(0)
    return consumed, remaining


def stock_aging_report(tenant, warehouse=None, as_of=None):
    """Return aged stock rows, with an exception bucket for ledger mismatches."""
    tz = ZoneInfo(tenant.timezone)
    today = as_of or datetime.now(tz).date()
    movements = (
        StockMovement.objects.filter(tenant=tenant)
        .select_related(
            "receipt_line__receipt",
            "transfer",
            "adjustment",
            "dispatch_line__dispatch__reversal",
        )
        .annotate(
            event_at=Case(
                When(transfer__isnull=False, then=F("transfer__created_at")),
                When(adjustment__isnull=False, then=F("adjustment__created_at")),
                When(
                    kind=StockMovement.Kind.DISPATCH_REVERSE,
                    then=F("dispatch_line__dispatch__reversal__created_at"),
                ),
                When(
                    dispatch_line__isnull=False,
                    then=F("dispatch_line__dispatch__created_at"),
                ),
                When(
                    kind=StockMovement.Kind.REVERSAL,
                    then=F("receipt_line__receipt__reversed_at"),
                ),
                default=F("receipt_line__receipt__created_at"),
                output_field=DateTimeField(),
            ),
            transfer_order=Case(
                When(kind=StockMovement.Kind.TRANSFER_OUT, then=0),
                When(kind=StockMovement.Kind.TRANSFER_IN, then=1),
                default=0,
                output_field=IntegerField(),
            ),
        )
        .order_by("event_at", "transfer_order", "id")
    )

    layers_by_position = defaultdict(list)
    transfer_layers = {}
    dispatch_layers = {}
    exceptions = set()

    for movement in movements.iterator(chunk_size=2000):
        position = (movement.warehouse_id, movement.item_id)
        quantity = abs(movement.quantity)

        if movement.kind == StockMovement.Kind.RECEIPT:
            received_on = movement.receipt_line.receipt.received_on
            layers_by_position[position].append(
                {
                    "quantity": quantity,
                    "origin_date": received_on,
                    "source": ("receipt", movement.receipt_line_id),
                }
            )
        elif movement.kind == StockMovement.Kind.REVERSAL:
            source = ("receipt", movement.receipt_line_id)
            layers = layers_by_position[position]
            remaining = quantity
            for layer in list(layers):
                if layer["source"] != source:
                    continue
                portion = min(remaining, layer["quantity"])
                layer["quantity"] -= portion
                remaining -= portion
                if layer["quantity"] == ZERO:
                    layers.remove(layer)
                if remaining == ZERO:
                    break
            if remaining:
                exceptions.add(position)
        elif movement.kind in (
            StockMovement.Kind.OPENING,
            StockMovement.Kind.STOCKTAKE,
        ) and movement.quantity > ZERO:
            layers_by_position[position].append(
                {
                    "quantity": quantity,
                    "origin_date": None,
                    "source": ("adjustment", movement.pk),
                }
            )
        elif movement.kind in (
            StockMovement.Kind.TRANSFER_OUT,
            StockMovement.Kind.DISPATCH,
            StockMovement.Kind.STOCKTAKE,
        ) and movement.quantity < ZERO:
            consumed, remaining = _consume(layers_by_position[position], quantity)
            if remaining:
                exceptions.add(position)
            if movement.kind == StockMovement.Kind.TRANSFER_OUT:
                transfer_layers[movement.transfer_id] = consumed
            elif movement.kind == StockMovement.Kind.DISPATCH:
                dispatch_layers[movement.dispatch_line_id] = consumed
        elif movement.kind == StockMovement.Kind.TRANSFER_IN:
            source_layers = transfer_layers.pop(movement.transfer_id, [])
            moved_quantity = sum((layer["quantity"] for layer in source_layers), ZERO)
            for layer in source_layers:
                layers_by_position[position].append(layer)
            if moved_quantity != quantity:
                exceptions.add(position)
        elif movement.kind == StockMovement.Kind.DISPATCH_REVERSE:
            source_layers = dispatch_layers.get(movement.dispatch_line_id, [])
            restored = []
            remaining = quantity
            for layer in source_layers:
                portion = min(remaining, layer["quantity"])
                if portion:
                    restored.append({**layer, "quantity": portion})
                    remaining -= portion
                if remaining == ZERO:
                    break
            layers_by_position[position].extend(restored)
            if remaining:
                exceptions.add(position)

    positions = StockBalance.objects.filter(tenant=tenant).select_related(
        "warehouse", "item"
    )
    if warehouse:
        positions = positions.filter(warehouse=warehouse)
    rows = []
    for balance in positions.order_by("warehouse__code", "item__name", "id"):
        position = (balance.warehouse_id, balance.item_id)
        layers = layers_by_position[position]
        replayed = sum((layer["quantity"] for layer in layers), ZERO)
        if replayed != balance.quantity:
            exceptions.add(position)
        if position in exceptions:
            rows.append(
                {
                    "warehouse": balance.warehouse,
                    "item": balance.item,
                    "unit": balance.unit,
                    "age_bucket": "Needs reconciliation",
                    "quantity": balance.quantity,
                    "reconciliation_required": True,
                }
            )
            continue
        by_bucket = defaultdict(lambda: ZERO)
        for layer in layers:
            if layer["quantity"] > ZERO:
                by_bucket[_age_bucket(layer["origin_date"], today)] += layer["quantity"]
        buckets = (
            "0–30 days",
            "31–60 days",
            "61–90 days",
            "Over 90 days",
            "Unknown age",
        )
        for bucket in buckets:
            quantity = by_bucket[bucket]
            if quantity:
                rows.append(
                    {
                        "warehouse": balance.warehouse,
                        "item": balance.item,
                        "unit": balance.unit,
                        "age_bucket": bucket,
                        "quantity": quantity,
                        "reconciliation_required": False,
                    }
                )
    return rows
