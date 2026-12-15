from decimal import Decimal

from django.db import transaction
from django.db.models import DecimalField, Q, Sum
from django.db.models.functions import Coalesce

from apps.inventory.models import (
    GoodsReceiptLine,
    SalesDispatchLine,
    StockAdjustment,
    StockBalance,
    StockMovement,
    StockTransfer,
)
from apps.inventory.services import average_cost, extended_value
from apps.tenants.models import Tenant


def order_lines_with_receipts(order):
    return order.lines.select_related("item").annotate(
        received_quantity=Coalesce(
            Sum(
                "receipt_lines__quantity",
                filter=Q(
                    receipt_lines__receipt__reversed_at__isnull=True,
                    receipt_lines__receipt__tenant_id=order.tenant_id,
                ),
            ),
            Decimal(0),
            output_field=DecimalField(max_digits=18, decimal_places=4),
        )
    )


def receipt_lines(order):
    rows = []
    for line in order_lines_with_receipts(order):
        line.remaining_quantity = line.quantity - line.received_quantity
        if line.item.kind == "product":
            rows.append(line)
    return rows


@transaction.atomic
def stock_discrepancies(tenant):
    # Observe one complete posting; do not compare balances mid-transaction.
    Tenant.objects.select_for_update().get(pk=tenant.pk)
    totals = {
        (row["warehouse_id"], row["item_id"], row["unit"]): row["total"]
        for row in StockMovement.objects.filter(tenant=tenant)
        .values("warehouse_id", "item_id", "unit")
        .annotate(total=Sum("quantity"))
    }
    errors = []
    for balance in StockBalance.objects.filter(tenant=tenant):
        if balance.quantity != totals.pop(
            (balance.warehouse_id, balance.item_id, balance.unit), Decimal(0)
        ):
            errors.append(f"Balance {balance.pk} differs from movement history.")
        if (
            balance.inventory_value is not None
            and balance.average_unit_cost
            != average_cost(balance.inventory_value, balance.quantity)
        ):
            errors.append(f"Balance {balance.pk} has inconsistent valuation.")
    if totals:
        errors.append("Movement history has missing stock balances.")
    for line in (
        SalesDispatchLine.objects.filter(dispatch__tenant=tenant)
        .select_related("dispatch__reversal", "invoice_line")
        .prefetch_related("stockmovement_set")
        .iterator(chunk_size=200)
    ):
        legs = list(line.stockmovement_set.all())
        sent = [leg for leg in legs if leg.kind == "dispatch"]
        returns = [leg for leg in legs if leg.kind == "dispatch_reverse"]
        returned_quantity = sum(leg.quantity for leg in returns)
        if (
            len(sent) != 1
            or sent[0].quantity != -line.quantity
            or len(legs) != len(sent) + len(returns)
            or returned_quantity > line.quantity
            or (
                hasattr(line.dispatch, "reversal")
                and returned_quantity != line.quantity
            )
            or any(
                leg.tenant_id != tenant.pk
                or leg.warehouse_id != line.dispatch.warehouse_id
                or leg.item_id != line.invoice_line.item_id
                or leg.item_name != line.item_name
                or leg.unit != line.unit
                for leg in legs
            )
        ):
            errors.append(f"Dispatch line {line.pk} has inconsistent movement history.")
        if len(sent) == 1 and returns:
            original = sent[0]
            value = original.value_delta
            if (
                any(leg.unit_cost != original.unit_cost for leg in returns)
                or (
                    value is None
                    and any(leg.value_delta is not None for leg in returns)
                )
                or (
                    value is not None
                    and (
                        any(leg.value_delta is None for leg in returns)
                        or sum(leg.value_delta or 0 for leg in returns) > -value
                        or (
                            returned_quantity == line.quantity
                            and sum(leg.value_delta or 0 for leg in returns) != -value
                        )
                    )
                )
            ):
                errors.append(f"Dispatch line {line.pk} has inconsistent return value.")
    for adjustment in (
        StockAdjustment.objects.filter(tenant=tenant)
        .prefetch_related("stockmovement")
        .iterator(chunk_size=200)
    ):
        leg = getattr(adjustment, "stockmovement", None)
        if (not adjustment.difference and leg is not None) or (
            adjustment.difference
            and (
                leg is None
                or leg.kind != adjustment.kind
                or leg.quantity != adjustment.difference
                or leg.tenant_id != tenant.pk
                or leg.warehouse_id != adjustment.warehouse_id
                or leg.item_id != adjustment.item_id
                or leg.unit != adjustment.unit
                or leg.item_name != adjustment.item_name
            )
        ):
            errors.append(
                f"Adjustment {adjustment.pk} has inconsistent movement history."
            )
    for transfer in (
        StockTransfer.objects.filter(tenant=tenant)
        .prefetch_related("stockmovement_set")
        .iterator(chunk_size=200)
    ):
        legs = list(transfer.stockmovement_set.all())
        expected = {
            "transfer_out": (transfer.source_id, -transfer.quantity),
            "transfer_in": (transfer.destination_id, transfer.quantity),
        }
        if len(legs) != 2 or any(
            leg.kind not in expected
            or (leg.warehouse_id, leg.quantity) != expected[leg.kind]
            or leg.tenant_id != tenant.pk
            or leg.item_id != transfer.item_id
            or leg.unit != transfer.unit
            for leg in legs
        ):
            errors.append(f"Transfer {transfer.pk} has inconsistent movement history.")
        if len(legs) == 2 and (
            legs[0].unit_cost != legs[1].unit_cost
            or legs[0].value_delta
            != (-legs[1].value_delta if legs[1].value_delta is not None else None)
        ):
            errors.append(f"Transfer {transfer.pk} has inconsistent carrying value.")
    for line in (
        GoodsReceiptLine.objects.filter(receipt__tenant=tenant)
        .select_related("receipt", "order_line")
        .prefetch_related("stockmovement_set")
        .iterator(chunk_size=200)
    ):
        expected = {"receipt": line.quantity}
        if line.receipt.reversed_at:
            expected["reversal"] = -line.quantity
        legs = list(line.stockmovement_set.all())
        if len(legs) != len(expected) or any(
            leg.kind not in expected
            or leg.quantity != expected[leg.kind]
            or leg.tenant_id != tenant.pk
            or leg.warehouse_id != line.receipt.warehouse_id
            or leg.item_id != line.order_line.item_id
            or leg.unit != line.unit
            for leg in legs
        ):
            errors.append(f"Receipt line {line.pk} has inconsistent movement history.")
        incoming = next((leg for leg in legs if leg.kind == "receipt"), None)
        if (
            incoming
            and line.unit_cost is not None
            and (
                incoming.unit_cost != line.unit_cost
                or incoming.value_delta != extended_value(line.quantity, line.unit_cost)
            )
        ):
            errors.append(f"Receipt line {line.pk} has inconsistent purchase cost.")
    return errors
