import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from apps.tenants.models import Tenant


class CatalogItem(models.Model):
    class Kind(models.TextChoices):
        PRODUCT = "product", "Product"
        SERVICE = "service", "Service"

    class TaxTreatment(models.TextChoices):
        TAXABLE = "taxable", "Taxable"
        EXEMPT = "exempt", "Exempt"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="catalog_items"
    )
    sku = models.CharField(max_length=64, null=True, blank=True)
    variant_of = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="variants"
    )
    size = models.CharField(max_length=30, blank=True)
    colour = models.CharField(max_length=40, blank=True)
    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    description = models.TextField(max_length=1000, blank=True)
    unit = models.CharField(max_length=40, blank=True)
    price = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    hsn_sac = models.CharField(
        max_length=16,
        blank=True,
        default="",
        validators=[RegexValidator(r"\A[0-9]+\Z", "Enter a numeric HSN or SAC code.")],
    )
    tax_treatment = models.CharField(
        max_length=12,
        choices=TaxTreatment.choices,
        null=True,
        blank=True,
        default=None,
    )
    tax_rate = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    active = models.BooleanField(default=True)
    storefront_published = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_catalog_items",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_catalog_items",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(
                F("variant_of"),
                Lower("size"),
                Lower("colour"),
                condition=Q(variant_of__isnull=False),
                name="catalog_unique_variant_options",
            ),
            models.CheckConstraint(
                condition=Q(variant_of__isnull=True, size="", colour="")
                | (
                    Q(variant_of__isnull=False, kind="product", sku__isnull=False)
                    & ~Q(sku="")
                    & (~Q(size="") | ~Q(colour=""))
                ),
                name="catalog_variant_valid",
            ),
            models.UniqueConstraint(
                F("tenant"),
                Lower("sku"),
                condition=Q(sku__isnull=False) & ~Q(sku=""),
                name="uq_catalog_tenant_sku_ci",
            ),
            models.CheckConstraint(
                # PostgreSQL orders numeric NaN above finite values. Include the
                # field's upper bound so nonnegative checks cannot admit NaN.
                condition=Q(price__isnull=True)
                | Q(price__gte=0, price__lte=Decimal("9999999999.9999")),
                name="catalog_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=(
                    Q(tax_treatment__isnull=True, tax_rate__isnull=True, hsn_sac="")
                    | (
                        Q(tax_treatment__isnull=False, tax_rate__isnull=False)
                        & Q(hsn_sac__regex=r"\A[0-9]+\Z")
                        & (
                            Q(
                                tax_treatment="taxable",
                                tax_rate__gt=0,
                                tax_rate__lte=Decimal("999.9999"),
                            )
                            | Q(tax_treatment="exempt", tax_rate=0)
                        )
                    )
                ),
                name="catalog_tax_fields_consistent",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "name"], name="catalog_tenant_name_idx"),
            models.Index(fields=["tenant", "active"], name="catalog_tenant_active_idx"),
            models.Index(
                fields=["tenant", "created_at"], name="catalog_tenant_created_idx"
            ),
        ]

    @property
    def is_invoice_ready(self):
        return (
            self.price is not None
            and bool(self.hsn_sac)
            and self.tax_treatment is not None
            and self.tax_rate is not None
        )

    def clean(self):
        super().clean()
        if (
            isinstance(self.price, Decimal)
            and self.price.is_finite()
            and self.price < 0
        ):
            raise ValidationError({"price": "Price cannot be negative."})
        if not self.tax_treatment:
            if self.tax_rate is not None or self.hsn_sac:
                raise ValidationError(
                    "Set the HSN/SAC and tax treatment together with the tax rate."
                )
            return
        if not self.hsn_sac:
            raise ValidationError({"hsn_sac": "Enter the item's HSN/SAC code."})
        if self.tax_treatment == self.TaxTreatment.TAXABLE:
            if self.tax_rate is None or (
                isinstance(self.tax_rate, Decimal)
                and self.tax_rate.is_finite()
                and self.tax_rate <= 0
            ):
                raise ValidationError(
                    {"tax_rate": "Enter a positive GST rate for taxable items."}
                )
        elif self.tax_treatment == self.TaxTreatment.EXEMPT:
            if self.tax_rate not in (None, 0):
                raise ValidationError(
                    {"tax_rate": "Exempt items must have a zero rate."}
                )
            self.tax_rate = 0

    def __str__(self):
        return self.name


class StorefrontOrder(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CONFIRMED = "confirmed", "Confirmed"
        REJECTED = "rejected", "Rejected"
        DISPATCHED = "dispatched", "Dispatched"

    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)
    warehouse = models.ForeignKey(
        "inventory.Warehouse", null=True, blank=True, on_delete=models.PROTECT
    )
    dispatch = models.OneToOneField(
        "inventory.SalesDispatch", null=True, blank=True, on_delete=models.PROTECT
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT
    )
    name = models.CharField(max_length=160)
    email = models.EmailField()
    phone = models.CharField(max_length=32)
    address = models.TextField(max_length=1000)
    currency = models.CharField(max_length=3)
    subtotal = models.DecimalField(max_digits=22, decimal_places=4)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "id"]
        indexes = [models.Index(fields=["tenant", "-created_at"])]


class StorefrontOrderLine(models.Model):
    order = models.ForeignKey(
        StorefrontOrder, on_delete=models.PROTECT, related_name="lines"
    )
    item = models.ForeignKey(CatalogItem, on_delete=models.PROTECT)
    name = models.CharField(max_length=200)
    size = models.CharField(max_length=30, blank=True)
    colour = models.CharField(max_length=40, blank=True)
    unit = models.CharField(max_length=40, blank=True)
    quantity = models.PositiveSmallIntegerField()
    unit_price = models.DecimalField(max_digits=14, decimal_places=4)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=1, quantity__lte=99),
                name="storefront_quantity_range",
            ),
        ]

    @property
    def subtotal(self):
        return self.quantity * self.unit_price


class StorefrontShipment(models.Model):
    class Status(models.TextChoices):
        SHIPPED = "shipped", "Shipped"
        DELIVERED = "delivered", "Delivered"
        RETURNED = "returned", "Returned"

    dispatch = models.OneToOneField(
        "inventory.SalesDispatch", on_delete=models.PROTECT, related_name="shipment"
    )
    courier = models.CharField(max_length=100)
    tracking_number = models.CharField(max_length=100)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.SHIPPED
    )
    updated_at = models.DateTimeField(auto_now=True)


class StorefrontCOD(models.Model):
    shipment = models.OneToOneField(
        StorefrontShipment, on_delete=models.PROTECT, related_name="cod"
    )
    expected_amount = models.DecimalField(max_digits=18, decimal_places=2)
    remitted_amount = models.DecimalField(
        max_digits=18, decimal_places=2, null=True, blank=True
    )
    courier_fee = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    remittance_reference = models.CharField(max_length=100, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(expected_amount__gt=0, courier_fee__gte=0)
                & (
                    Q(
                        remitted_amount__isnull=True,
                        courier_fee=0,
                        remittance_reference="",
                    )
                    | (
                        Q(remitted_amount__isnull=False, remitted_amount__gte=0)
                        & ~Q(remittance_reference="")
                    )
                ),
                name="storefront_cod_amounts_valid",
            )
        ]

    @property
    def variance(self):
        if self.remitted_amount is None:
            return None
        return self.remitted_amount + self.courier_fee - self.expected_amount

    @property
    def status_label(self):
        variance = self.variance
        if variance is None:
            return "Awaiting remittance"
        return "Reconciled" if variance == 0 else "Discrepancy"
