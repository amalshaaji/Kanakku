"""Physical dispatches are independent of invoicing and payment transactions."""

import uuid
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import DecimalField, OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404

from apps.audit.services import record_event
from apps.inventory.models import (
    SalesDispatch,
    SalesDispatchLine,
    SalesDispatchReversal,
    StockMovement,
)
from apps.inventory.services import (
    add_valuation,
    balance,
    change,
    event,
    extended_value,
    finish,
    item_for_stock,
    movement,
    permission,
    persist_balance,
    remove_valuation,
    text,
    warehouse,
)
from apps.sales.models import Invoice, InvoiceLine
from apps.sales.services import command_replay, today_for
from apps.sales.validation import exact_decimal


def invoice_dispatch_lines(invoice):
    # Separate scalar subqueries prevent credit/dispatch joins multiplying sums.
    dispatched = (
        SalesDispatchLine.objects.filter(
            invoice_line_id=OuterRef("pk"),
            dispatch__tenant=invoice.tenant,
            dispatch__reversal__isnull=True,
        )
        .values("invoice_line_id")
        .annotate(total=Sum("quantity"))
        .values("total")
    )
    partial_returns = (
        StockMovement.objects.filter(
            dispatch_line__invoice_line_id=OuterRef("pk"),
            dispatch_line__dispatch__reversal__isnull=True,
            tenant=invoice.tenant,
            kind=StockMovement.Kind.DISPATCH_REVERSE,
        )
        .values("dispatch_line__invoice_line_id")
        .annotate(total=Sum("quantity"))
        .values("total")
    )
    credited = (
        InvoiceLine.objects.filter(
            source_line_id=OuterRef("pk"),
            tenant=invoice.tenant,
            invoice__state="issued",
            invoice__kind="credit_note",
            invoice__parent=invoice,
        )
        .values("source_line_id")
        .annotate(total=Sum("quantity"))
        .values("total")
    )
    quantity = DecimalField(max_digits=18, decimal_places=4)
    rows = list(
        invoice.lines.filter(
            tenant=invoice.tenant,
            item__tenant=invoice.tenant,
            item__kind="product",
        )
        .select_related("item")
        .annotate(
            dispatched_quantity=Coalesce(
                Subquery(dispatched[:1]), Decimal(0), output_field=quantity
            )
            - Coalesce(
                Subquery(partial_returns[:1]), Decimal(0), output_field=quantity
            ),
            credited_quantity=Coalesce(
                Subquery(credited[:1]), Decimal(0), output_field=quantity
            ),
        )
    )
    for row in rows:
        row.remaining_quantity = max(
            Decimal(0), row.quantity - row.credited_quantity - row.dispatched_quantity
        )
    return rows


@transaction.atomic
def dispatch_goods(
    *,
    tenant,
    actor,
    invoice_id,
    warehouse_id,
    dispatched_on,
    reference,
    goods_dispatched,
    lines,
    key,
    notes="",
    correlation_id="",
):
    tenant = permission(tenant, actor)
    key, fingerprint, replay = command_replay(
        tenant=tenant,
        operation="stock.dispatch",
        key=key,
        payload={
            "invoice": invoice_id,
            "warehouse": warehouse_id,
            "date": dispatched_on,
            "reference": reference,
            "lines": lines,
            "notes": notes,
            "goods_dispatched": goods_dispatched,
        },
    )
    if replay:
        return get_object_or_404(SalesDispatch, tenant=tenant, pk=replay)
    if goods_dispatched is not True:
        raise ValidationError("Confirm that the entered goods have left the warehouse.")
    invoice = get_object_or_404(
        Invoice.objects.select_for_update(),
        tenant=tenant,
        pk=invoice_id,
        state="issued",
        kind="invoice",
    )
    wh = warehouse(tenant, warehouse_id)
    try:
        day = (
            dispatched_on
            if type(dispatched_on) is date
            else date.fromisoformat(str(dispatched_on))
        )
    except (ValueError, TypeError) as error:
        raise ValidationError("Enter a valid dispatch date.") from error
    if day < invoice.issue_date or day > today_for(tenant):
        raise ValidationError(
            "Dispatch date must be on or after the invoice date "
            "and no later than today."
        )
    ref = text(
        text(reference, "dispatch reference", 100, True).upper(),
        "dispatch reference",
        100,
        True,
    )
    if SalesDispatch.objects.filter(
        tenant=tenant, invoice=invoice, reference=ref
    ).exists():
        raise ValidationError(
            "This dispatch reference was already used for this invoice, "
            "including reversed dispatches."
        )
    if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
        raise ValidationError("Dispatch between 1 and 100 invoice lines.")
    available = {str(row.pk): row for row in invoice_dispatch_lines(invoice)}
    prepared, seen = [], set()
    for raw in lines:
        if not isinstance(raw, dict):
            raise ValidationError("Invalid dispatch line.")
        try:
            line_id = str(uuid.UUID(str(raw.get("invoice_line_id"))))
        except (ValueError, TypeError, AttributeError) as error:
            raise ValidationError("Choose a valid invoice line.") from error
        line = available.get(line_id)
        if line is None:
            raise ValidationError(
                "Choose a product line from this invoice; "
                "services cannot be dispatched."
            )
        if line_id in seen:
            raise ValidationError("Choose each invoice line only once.")
        seen.add(line_id)
        item = item_for_stock(tenant, line.item_id, active=True)
        if item.unit != line.unit:
            raise ValidationError(
                "The product's unit differs from the issued invoice. "
                "Stock cannot be converted automatically."
            )
        qty = exact_decimal(raw.get("quantity"), positive=True)
        if qty > line.remaining_quantity:
            raise ValidationError(
                "Dispatch exceeds the remaining uncredited quantity "
                f"for {line.description}."
            )
        prepared.append((line, item, qty))
    obj = SalesDispatch.objects.create(
        tenant=tenant,
        invoice=invoice,
        warehouse=wh,
        reference=ref,
        dispatched_on=day,
        notes=text(notes, "dispatch notes"),
        created_by=actor,
    )
    for line, item, qty in prepared:
        # Re-read after each posting: several invoice lines can share a product.
        row = balance(tenant, wh, item)
        unit_cost, value = remove_valuation(row, qty)
        change(row, -qty)
        persist_balance(row)
        saved = SalesDispatchLine.objects.create(
            dispatch=obj,
            invoice_line=line,
            item_name=item.name,
            unit=line.unit,
            quantity=qty,
        )
        movement(
            tenant,
            wh,
            item,
            -qty,
            "dispatch",
            actor,
            dispatch_line=saved,
            unit_cost=unit_cost,
            value_delta=-value if value is not None else None,
        )
    event(obj, actor, "stock.dispatched", correlation_id)
    return finish(tenant, "stock.dispatch", key, fingerprint, obj)


@transaction.atomic
def reverse_dispatch(
    *,
    tenant,
    actor,
    dispatch_id,
    reason,
    goods_returned,
    key,
    correlation_id="",
    quantities=None,
):
    tenant = permission(tenant, actor)
    payload = {"dispatch": dispatch_id, "reason": reason, "returned": goods_returned}
    if quantities is not None:
        payload["quantities"] = quantities
    key, fingerprint, replay = command_replay(
        tenant=tenant,
        operation="stock.dispatch_reverse",
        key=key,
        payload=payload,
    )
    if replay:
        return get_object_or_404(SalesDispatch, tenant=tenant, pk=replay)
    obj = get_object_or_404(
        SalesDispatch.objects.select_for_update(), tenant=tenant, pk=dispatch_id
    )
    if SalesDispatchReversal.objects.filter(dispatch=obj, tenant=tenant).exists():
        raise ValidationError("This dispatch has already been reversed.")
    if goods_returned is not True:
        raise ValidationError(
            "Confirm that all goods are back in the original warehouse "
            "before reversing."
        )
    reason = text(reason, "dispatch reversal reason", 1000, True)
    wh = warehouse(tenant, obj.warehouse_id)
    lines = list(obj.lines.select_related("invoice_line"))
    if quantities is not None and (
        not quantities or set(quantities) - {str(line.pk) for line in lines}
    ):
        raise ValidationError(
            "Choose a dispatched product and enter a return quantity."
        )

    fully_returned = True
    for line in lines:
        returned = StockMovement.objects.filter(
            tenant=tenant, dispatch_line=line, kind=StockMovement.Kind.DISPATCH_REVERSE
        ).aggregate(quantity=Sum("quantity"), value=Sum("value_delta"))
        previous_quantity = returned["quantity"] or Decimal(0)
        remaining = line.quantity - previous_quantity
        if quantities is None:
            quantity = remaining
        elif str(line.pk) in quantities:
            quantity = exact_decimal(
                quantities[str(line.pk)], maximum=line.quantity, positive=True
            )
        else:
            quantity = Decimal(0)
        if quantity > remaining:
            raise ValidationError(
                "A return cannot exceed the quantity still dispatched."
            )
        fully_returned = fully_returned and quantity == remaining
        if not quantity:
            continue
        item = item_for_stock(tenant, line.invoice_line.item_id)
        if item.unit != line.unit:
            raise ValidationError(
                "The product's unit differs from the dispatch history."
            )
        row = balance(tenant, wh, item)
        original = StockMovement.objects.get(
            tenant=tenant, dispatch_line=line, kind=StockMovement.Kind.DISPATCH
        )
        value = None
        if original.value_delta is not None:
            sent_value = -original.value_delta
            target = (
                sent_value
                if quantity == remaining
                else min(
                    sent_value,
                    extended_value(previous_quantity + quantity, original.unit_cost),
                )
            )
            value = target - (returned["value"] or Decimal(0))
        change(row, quantity)
        add_valuation(row, quantity, original.unit_cost, value_delta=value)
        persist_balance(row)
        StockMovement.objects.create(
            tenant=tenant,
            warehouse=wh,
            item=item,
            item_name=line.item_name,
            unit=line.unit,
            kind=StockMovement.Kind.DISPATCH_REVERSE,
            quantity=quantity,
            dispatch_line=line,
            created_by=actor,
            unit_cost=original.unit_cost,
            value_delta=value,
        )
    if fully_returned:
        SalesDispatchReversal.objects.create(
            tenant=tenant,
            dispatch=obj,
            reason=reason,
            goods_returned=True,
            created_by=actor,
        )
        event(obj, actor, "stock.dispatch_reversed", correlation_id)
    else:
        record_event(
            tenant=tenant,
            actor=actor,
            action="stock.dispatch_partially_returned",
            entity_type=obj._meta.label_lower,
            entity_id=obj.pk,
            correlation_id=correlation_id,
            metadata={"reason": reason},
        )
    return finish(tenant, "stock.dispatch_reverse", key, fingerprint, obj)
