"""Allocate the tracked portion of tenant-serialized stock movements."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import F, Sum

from apps.inventory.models import BatchMovement, StockBalance, StockMovement

ZERO = Decimal(0)


def record_batch_movements(movement):
    kind = movement.kind
    quantity = movement.quantity
    receipt = movement.receipt_line
    if kind == StockMovement.Kind.RECEIPT:
        if receipt.batch_code:
            _post(movement, [(receipt.pk, quantity)])
        return
    if kind == StockMovement.Kind.TRANSFER_IN:
        sent = BatchMovement.objects.filter(
            movement__transfer=movement.transfer,
            movement__kind=StockMovement.Kind.TRANSFER_OUT,
        )
        _post(movement, [(row.receipt_line_id, -row.quantity) for row in sent])
        return
    if kind == StockMovement.Kind.DISPATCH_REVERSE:
        _restore_dispatch(movement)
        return
    if quantity >= 0:
        return

    balances = list(
        BatchMovement.objects.filter(
            movement__tenant_id=movement.tenant_id,
            movement__warehouse_id=movement.warehouse_id,
            movement__item_id=movement.item_id,
        )
        .values(
            "receipt_line_id",
            "receipt_line__expires_on",
            "receipt_line__receipt__received_on",
        )
        .annotate(available=Sum("quantity"))
        .filter(available__gt=0)
        .order_by(
            F("receipt_line__expires_on").asc(nulls_last=True),
            "receipt_line__receipt__received_on",
            "receipt_line_id",
        )
    )
    if not balances and kind != StockMovement.Kind.REVERSAL:
        return

    remaining = -quantity
    earlier_total = (
        StockBalance.objects.get(
            tenant_id=movement.tenant_id,
            warehouse_id=movement.warehouse_id,
            item_id=movement.item_id,
        ).quantity
        - quantity
    )
    untracked = earlier_total - sum(row["available"] for row in balances)
    if kind == StockMovement.Kind.REVERSAL:
        has_allocation = BatchMovement.objects.filter(
            receipt_line_id=receipt.pk, movement__kind=StockMovement.Kind.RECEIPT
        ).exists()
        if has_allocation:
            available = next(
                (
                    row["available"]
                    for row in balances
                    if row["receipt_line_id"] == receipt.pk
                ),
                ZERO,
            )
            if available < remaining:
                raise ValidationError(
                    "The original batch is no longer available in this warehouse."
                )
            _post(movement, [(receipt.pk, quantity)])
        elif untracked < remaining:
            raise ValidationError(
                "There is insufficient untracked stock to reverse this receipt."
            )
        return

    allocations = []
    for row in balances:
        expiry = row["receipt_line__expires_on"]
        if (
            kind == StockMovement.Kind.DISPATCH
            and expiry
            and expiry < movement.dispatch_line.dispatch.dispatched_on
        ):
            continue
        used = min(remaining, row["available"])
        if used:
            allocations.append((row["receipt_line_id"], -used))
            remaining -= used
        if not remaining:
            break
    if remaining > untracked:
        raise ValidationError(
            "There is insufficient unexpired stock for this dispatch."
        )
    _post(movement, allocations)


def _restore_dispatch(movement):
    allocations = (
        BatchMovement.objects.filter(
            movement__dispatch_line=movement.dispatch_line,
            movement__kind=StockMovement.Kind.DISPATCH,
        )
        .select_related("receipt_line")
        .order_by(
            F("receipt_line__expires_on").asc(nulls_last=True),
            "receipt_line__receipt__received_on",
            "receipt_line_id",
        )
    )
    restored = dict(
        BatchMovement.objects.filter(
            movement__dispatch_line=movement.dispatch_line,
            movement__kind=StockMovement.Kind.DISPATCH_REVERSE,
        )
        .values("receipt_line_id")
        .annotate(total=Sum("quantity"))
        .values_list("receipt_line_id", "total")
    )
    remaining = movement.quantity
    returned = []
    for row in allocations:
        amount = min(remaining, -row.quantity - restored.get(row.receipt_line_id, ZERO))
        if amount > 0:
            returned.append((row.receipt_line_id, amount))
            remaining -= amount
        if not remaining:
            break
    _post(movement, returned)


def _post(movement, allocations):
    BatchMovement.objects.bulk_create(
        BatchMovement(movement=movement, receipt_line_id=receipt_id, quantity=quantity)
        for receipt_id, quantity in allocations
    )
