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
    reorder_point = models.DecimalField(max_digits=18, decimal_places=4, default=0)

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

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["receipt", "order_line"], name="stock_receipt_line_unique"
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0, quantity__lte="999999.9999"),
                name="stock_receipt_qty_valid",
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


class StockMovement(ImmutableLedger):
    class Kind(models.TextChoices):
        RECEIPT = "receipt", "Goods receipt"
        REVERSAL = "reversal", "Receipt reversal"
        TRANSFER_OUT = "transfer_out", "Transfer out"
        TRANSFER_IN = "transfer_in", "Transfer in"

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT)
    item = models.ForeignKey("catalog.CatalogItem", on_delete=models.PROTECT)
    item_name = models.CharField(max_length=200)
    unit = models.CharField(max_length=40)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    quantity = models.DecimalField(max_digits=18, decimal_places=4)
    receipt_line = models.ForeignKey(
        GoodsReceiptLine, on_delete=models.PROTECT, null=True, blank=True
    )
    transfer = models.ForeignKey(
        StockTransfer, on_delete=models.PROTECT, null=True, blank=True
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
                condition=(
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
                ),
                name="stock_movement_source_valid",
            ),
        ]
