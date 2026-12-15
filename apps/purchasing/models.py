import uuid

from django.conf import settings
from django.db import models

from apps.tenants.models import Tenant


class Supplier(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Archived"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="suppliers"
    )
    name = models.CharField(max_length=200)
    company_name = models.CharField(max_length=200, blank=True)
    email = models.EmailField(max_length=254, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    address = models.TextField(max_length=1000, blank=True)
    country = models.CharField(max_length=2, blank=True)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.ACTIVE
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_suppliers",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_suppliers",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        indexes = [
            models.Index(fields=["tenant", "name"], name="supplier_tenant_name_idx"),
            models.Index(
                fields=["tenant", "status"], name="supplier_tenant_status_idx"
            ),
            models.Index(
                fields=["tenant", "created_at"], name="supplier_tenant_created_idx"
            ),
        ]

    def __str__(self):
        return self.company_name or self.name


class PurchaseOrder(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ISSUED = "issued", "Issued"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)
    supplier = models.ForeignKey(
        Supplier, on_delete=models.PROTECT, related_name="orders"
    )
    number = models.CharField(max_length=20, null=True, blank=True)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.DRAFT
    )
    revision = models.PositiveIntegerField(default=1)
    order_date = models.DateField()
    expected_on = models.DateField(null=True, blank=True)
    reference = models.CharField(max_length=100, blank=True)
    delivery_address = models.TextField(max_length=1000, blank=True)
    notes = models.TextField(max_length=1000, blank=True)
    currency = models.CharField(max_length=3, default="INR")
    supplier_snapshot = models.JSONField(default=dict)
    total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="purchase_orders_created",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="purchase_orders_updated",
    )
    issued_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.TextField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["tenant", "status", "created_at"],
                name="po_tenant_status_created_idx",
            )
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "number"], name="po_tenant_number_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["draft", "issued", "cancelled"]),
                name="po_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(total__gte=0, total__lte="9999999999999999.99"),
                name="po_total_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(revision__gte=1), name="po_revision_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(expected_on__isnull=True)
                | models.Q(expected_on__gte=models.F("order_date")),
                name="po_dates_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        status="draft",
                        number__isnull=True,
                        issued_at__isnull=True,
                        cancelled_at__isnull=True,
                    )
                    | models.Q(
                        status="issued",
                        number__isnull=False,
                        issued_at__isnull=False,
                        cancelled_at__isnull=True,
                    )
                    | (
                        models.Q(status="cancelled", cancelled_at__isnull=False)
                        & ~models.Q(cancellation_reason="")
                    )
                ),
                name="po_lifecycle_valid",
            ),
        ]

    def __str__(self):
        return self.number or f"Draft {str(self.pk)[:8]}"


class PurchaseOrderLine(models.Model):
    order = models.ForeignKey(
        PurchaseOrder, on_delete=models.PROTECT, related_name="lines"
    )
    item = models.ForeignKey("catalog.CatalogItem", on_delete=models.PROTECT)
    position = models.PositiveSmallIntegerField()
    description = models.CharField(max_length=200)
    sku = models.CharField(max_length=64, blank=True)
    unit = models.CharField(max_length=40, blank=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=4)
    unit_price = models.DecimalField(max_digits=14, decimal_places=4)
    total = models.DecimalField(max_digits=18, decimal_places=2)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(
                fields=["order", "position"], name="po_line_position_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0, quantity__lte="999999.9999"),
                name="po_line_quantity_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    unit_price__gte=0, unit_price__lte="9999999999.9999"
                ),
                name="po_line_price_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(total__gte=0, total__lte="9999999999999999.99"),
                name="po_line_total_valid",
            ),
        ]


class PurchaseOrderSequence(models.Model):
    tenant = models.OneToOneField(Tenant, on_delete=models.PROTECT, primary_key=True)
    next_number = models.PositiveIntegerField(default=1)


class SupplierBill(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT)
    reference = models.CharField(max_length=100)
    bill_date = models.DateField()
    due_date = models.DateField()
    total = models.DecimalField(max_digits=18, decimal_places=2)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                models.F("supplier"),
                models.functions.Lower("reference"),
                name="supplier_bill_reference_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(total__gt=0, total__lte="9999999999999999.99"),
                name="supplier_bill_total_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(due_date__gte=models.F("bill_date")),
                name="supplier_bill_due_valid",
            ),
        ]


class SupplierPayment(models.Model):
    class Kind(models.TextChoices):
        PAYMENT = "payment", "Payment"
        CREDIT = "credit", "Credit note"

    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.PAYMENT)
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bill = models.ForeignKey(
        SupplierBill, on_delete=models.PROTECT, related_name="payments"
    )
    reference = models.CharField(max_length=100)
    paid_on = models.DateField()
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=["payment", "credit"]),
                name="supplier_settlement_kind_valid",
            ),
            models.UniqueConstraint(
                models.F("bill"),
                models.functions.Lower("reference"),
                name="supplier_payment_reference_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0, amount__lte="9999999999999999.99"),
                name="supplier_payment_amount_valid",
            ),
        ]
