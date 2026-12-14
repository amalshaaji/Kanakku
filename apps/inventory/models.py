import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

MAX_STOCK = "99999999999999.9999"


class Warehouse(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    code = models.CharField(max_length=32)
    name = models.CharField(max_length=100)
    address = models.TextField(max_length=1000, blank=True)
    active = models.BooleanField(default=True)
    revision = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "code"], name="stock_warehouse_code_unique"
            )
        ]

    def __str__(self):
        return f"{self.code} — {self.name}"


class StockBalance(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT)
    item = models.ForeignKey("catalog.CatalogItem", on_delete=models.PROTECT)
    unit = models.CharField(max_length=40)
    quantity = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    revision = models.PositiveBigIntegerField(default=0)
    reorder_point = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    average_unit_cost = models.DecimalField(
        max_digits=20, decimal_places=6, null=True, blank=True
    )
    inventory_value = models.DecimalField(
        max_digits=32, decimal_places=2, null=True, blank=True
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["warehouse", "item"], name="stock_balance_unique"
            ),
            models.CheckConstraint(
                condition=Q(quantity__gte=0, quantity__lte=MAX_STOCK),
                name="stock_balance_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(reorder_point__gte=0, reorder_point__lte=MAX_STOCK),
                name="stock_reorder_point_valid",
            ),
            models.CheckConstraint(
                condition=Q(average_unit_cost__isnull=True)
                | Q(average_unit_cost__gte=0),
                name="stock_average_cost_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(inventory_value__isnull=True) | Q(inventory_value__gte=0),
                name="stock_inventory_value_nonnegative",
            ),
            models.CheckConstraint(
                condition=(
                    Q(inventory_value__isnull=True, average_unit_cost__isnull=True)
                    | Q(quantity=0, inventory_value=0, average_unit_cost__isnull=True)
                    | Q(
                        quantity__gt=0,
                        inventory_value__isnull=False,
                        average_unit_cost__isnull=False,
                    )
                ),
                name="stock_balance_valuation_consistent",
            ),
        ]
        indexes = [
            models.Index(
                fields=["tenant", "warehouse"], name="stock_balance_tenant_wh_idx"
            )
        ]


class GoodsReceipt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    order = models.ForeignKey(
        "purchasing.PurchaseOrder",
        on_delete=models.PROTECT,
        related_name="goods_receipts",
    )
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT)
    reference = models.CharField(max_length=100)
    received_on = models.DateField()
    notes = models.TextField(max_length=1000, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="goods_receipts_reversed",
    )
    reversal_reason = models.TextField(max_length=1000, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "order", "reference"],
                name="stock_receipt_reference_unique",
            ),
            models.CheckConstraint(
                condition=Q(
                    reversed_at__isnull=True,
                    reversed_by__isnull=True,
                    reversal_reason="",
                )
                | (
                    Q(reversed_at__isnull=False, reversed_by__isnull=False)
                    & ~Q(reversal_reason="")
                ),
                name="stock_receipt_reversal_valid",
            ),
        ]

    def __str__(self):
        return f"GR-{str(self.pk)[:8]}"


class ImmutableLedgerQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Stock history cannot be edited.")

    def delete(self):
        raise ValidationError("Stock history cannot be deleted.")


class ImmutableLedger(models.Model):
    objects = ImmutableLedgerQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Stock history cannot be edited.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Stock history cannot be deleted.")


class GoodsReceiptLine(ImmutableLedger):
    receipt = models.ForeignKey(
        GoodsReceipt, on_delete=models.PROTECT, related_name="lines"
    )
    order_line = models.ForeignKey(
        "purchasing.PurchaseOrderLine",
        on_delete=models.PROTECT,
        related_name="receipt_lines",
    )
    quantity = models.DecimalField(max_digits=10, decimal_places=4)
    unit = models.CharField(max_length=40)
    batch_code = models.CharField(max_length=80, blank=True, default="")
    expires_on = models.DateField(null=True, blank=True)
    unit_cost = models.DecimalField(
        max_digits=20, decimal_places=6, null=True, blank=True
    )

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(expires_on__isnull=True) | ~Q(batch_code=""),
                name="stock_receipt_expiry_requires_batch",
            ),
            models.UniqueConstraint(
                fields=["receipt", "order_line"], name="stock_receipt_line_unique"
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0, quantity__lte="999999.9999"),
                name="stock_receipt_qty_valid",
            ),
            models.CheckConstraint(
                condition=Q(unit_cost__isnull=True) | Q(unit_cost__gte=0),
                name="stock_receipt_cost_nonnegative",
            ),
        ]


class StockTransfer(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    source = models.ForeignKey(
        Warehouse, on_delete=models.PROTECT, related_name="transfers_out"
    )
    destination = models.ForeignKey(
        Warehouse, on_delete=models.PROTECT, related_name="transfers_in"
    )
    item = models.ForeignKey("catalog.CatalogItem", on_delete=models.PROTECT)
    item_name = models.CharField(max_length=200)
    unit = models.CharField(max_length=40)
    quantity = models.DecimalField(max_digits=18, decimal_places=4)
    notes = models.TextField(max_length=1000, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(source=models.F("destination")),
                name="stock_transfer_different_wh",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0, quantity__lte=MAX_STOCK),
                name="stock_transfer_qty_valid",
            ),
        ]

    def __str__(self):
        return f"TR-{str(self.pk)[:8]}"


class StockAdjustment(ImmutableLedger):
    class Kind(models.TextChoices):
        OPENING = "opening", "Opening stock"
        STOCKTAKE = "stocktake", "Stocktake"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT)
    item = models.ForeignKey("catalog.CatalogItem", on_delete=models.PROTECT)
    item_name = models.CharField(max_length=200)
    unit = models.CharField(max_length=40)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    quantity_before = models.DecimalField(max_digits=18, decimal_places=4)
    quantity_after = models.DecimalField(max_digits=18, decimal_places=4)
    reason = models.TextField(max_length=1000)
    unit_cost = models.DecimalField(
        max_digits=20, decimal_places=6, null=True, blank=True
    )
    value_after = models.DecimalField(
        max_digits=32, decimal_places=2, null=True, blank=True
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    quantity_before__gte=0,
                    quantity_before__lte=MAX_STOCK,
                    quantity_after__gte=0,
                    quantity_after__lte=MAX_STOCK,
                ),
                name="stock_adjustment_quantities_valid",
            ),
            models.CheckConstraint(
                condition=Q(kind="stocktake")
                | Q(kind="opening", quantity_before=0, quantity_after__gt=0),
                name="stock_adjustment_kind_valid",
            ),
            models.CheckConstraint(
                condition=~Q(reason=""), name="stock_adjustment_reason_required"
            ),
            models.UniqueConstraint(
                fields=["warehouse", "item"],
                condition=Q(kind="opening"),
                name="stock_opening_once",
            ),
            models.CheckConstraint(
                condition=Q(unit_cost__isnull=True) | Q(unit_cost__gte=0),
                name="stock_adjustment_cost_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(value_after__isnull=True) | Q(value_after__gte=0),
                name="stock_adjustment_value_nonnegative",
            ),
        ]

    @property
    def difference(self):
        return self.quantity_after - self.quantity_before

    def __str__(self):
        return f"ADJ-{str(self.pk)[:8]}"


class SalesDispatch(ImmutableLedger):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    invoice = models.ForeignKey(
        "sales.Invoice", on_delete=models.PROTECT, related_name="dispatches"
    )
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT)
    reference = models.CharField(max_length=100)
    dispatched_on = models.DateField()
    notes = models.TextField(max_length=1000, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "invoice", "reference"],
                name="stock_dispatch_reference_unique",
            ),
        ]

    def __str__(self):
        return f"SD-{str(self.pk)[:8]}"


class SalesDispatchLine(ImmutableLedger):
    dispatch = models.ForeignKey(
        SalesDispatch, on_delete=models.PROTECT, related_name="lines"
    )
    invoice_line = models.ForeignKey(
        "sales.InvoiceLine", on_delete=models.PROTECT, related_name="dispatch_lines"
    )
    item_name = models.CharField(max_length=200)
    unit = models.CharField(max_length=40)
    quantity = models.DecimalField(max_digits=14, decimal_places=4)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["dispatch", "invoice_line"],
                name="stock_dispatch_line_unique",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0, quantity__lte="9999999999.9999"),
                name="stock_dispatch_quantity_valid",
            ),
        ]


class SalesDispatchReversal(ImmutableLedger):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    dispatch = models.OneToOneField(
        SalesDispatch, on_delete=models.PROTECT, related_name="reversal"
    )
    reason = models.TextField(max_length=1000)
    goods_returned = models.BooleanField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(goods_returned=True) & ~Q(reason=""),
                name="stock_dispatch_return_confirmed",
            ),
        ]


class StockMovement(ImmutableLedger):
    class Kind(models.TextChoices):
        RECEIPT = "receipt", "Goods receipt"
        REVERSAL = "reversal", "Receipt reversal"
        TRANSFER_OUT = "transfer_out", "Transfer out"
        TRANSFER_IN = "transfer_in", "Transfer in"
        OPENING = "opening", "Opening stock"
        STOCKTAKE = "stocktake", "Stocktake adjustment"
        DISPATCH = "dispatch", "Sales dispatch"
        DISPATCH_REVERSE = "dispatch_reverse", "Dispatch reversal"

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT)
    item = models.ForeignKey("catalog.CatalogItem", on_delete=models.PROTECT)
    item_name = models.CharField(max_length=200)
    unit = models.CharField(max_length=40)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    quantity = models.DecimalField(max_digits=18, decimal_places=4)
    unit_cost = models.DecimalField(
        max_digits=20, decimal_places=6, null=True, blank=True
    )
    value_delta = models.DecimalField(
        max_digits=32, decimal_places=2, null=True, blank=True
    )
    receipt_line = models.ForeignKey(
        GoodsReceiptLine, on_delete=models.PROTECT, null=True, blank=True
    )
    transfer = models.ForeignKey(
        StockTransfer, on_delete=models.PROTECT, null=True, blank=True
    )
    adjustment = models.OneToOneField(
        StockAdjustment, on_delete=models.PROTECT, null=True, blank=True
    )
    dispatch_line = models.ForeignKey(
        SalesDispatchLine, on_delete=models.PROTECT, null=True, blank=True
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["tenant", "warehouse", "item"], name="stock_movement_lookup_idx"
            )
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["dispatch_line", "kind"],
                condition=Q(kind="dispatch"),
                name="stock_movement_dispatch_unique",
            ),
            models.UniqueConstraint(
                fields=["receipt_line", "kind"], name="stock_movement_receipt_unique"
            ),
            models.UniqueConstraint(
                fields=["transfer", "kind"], name="stock_movement_transfer_unique"
            ),
            models.CheckConstraint(
                condition=Q(
                    quantity__gte="-99999999999999.9999", quantity__lte=MAX_STOCK
                )
                & ~Q(quantity=0),
                name="stock_movement_qty_valid",
            ),
            models.CheckConstraint(
                condition=Q(unit_cost__isnull=True) | Q(unit_cost__gte=0),
                name="stock_movement_cost_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(dispatch_line__isnull=True)
                & (
                    (
                        Q(adjustment__isnull=True)
                        & (
                            Q(
                                kind="receipt",
                                quantity__gt=0,
                                receipt_line__isnull=False,
                                transfer__isnull=True,
                            )
                            | Q(
                                kind="reversal",
                                quantity__lt=0,
                                receipt_line__isnull=False,
                                transfer__isnull=True,
                            )
                            | Q(
                                kind="transfer_in",
                                quantity__gt=0,
                                receipt_line__isnull=True,
                                transfer__isnull=False,
                            )
                            | Q(
                                kind="transfer_out",
                                quantity__lt=0,
                                receipt_line__isnull=True,
                                transfer__isnull=False,
                            )
                        )
                    )
                    | (
                        Q(
                            adjustment__isnull=False,
                            receipt_line__isnull=True,
                            transfer__isnull=True,
                        )
                        & (Q(kind="opening", quantity__gt=0) | Q(kind="stocktake"))
                    )
                )
                | (
                    Q(
                        dispatch_line__isnull=False,
                        receipt_line__isnull=True,
                        transfer__isnull=True,
                        adjustment__isnull=True,
                    )
                    & (
                        Q(kind="dispatch", quantity__lt=0)
                        | Q(kind="dispatch_reverse", quantity__gt=0)
                    )
                ),
                name="stock_movement_source_valid",
            ),
        ]


class BatchMovement(ImmutableLedger):
    """The tracked portion of an inventory movement, by originating receipt line."""

    movement = models.ForeignKey(
        StockMovement, on_delete=models.PROTECT, related_name="batch_movements"
    )
    receipt_line = models.ForeignKey(
        GoodsReceiptLine, on_delete=models.PROTECT, related_name="batch_movements"
    )
    quantity = models.DecimalField(max_digits=18, decimal_places=4)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["movement", "receipt_line"], name="stock_batch_movement_unique"
            ),
            models.CheckConstraint(
                condition=~Q(quantity=0), name="stock_batch_movement_nonzero"
            ),
        ]
