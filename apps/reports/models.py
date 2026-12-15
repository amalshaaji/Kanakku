import uuid

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from apps.tenants.models import Tenant


class OperatingExpense(models.Model):
    class Category(models.TextChoices):
        RENT = "rent", "Rent"
        PAYROLL = "payroll", "Payroll"
        UTILITIES = "utilities", "Utilities"
        TRAVEL = "travel", "Travel"
        SUPPLIES = "supplies", "Office supplies"
        MARKETING = "marketing", "Marketing"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="operating_expenses"
    )
    date = models.DateField()
    category = models.CharField(max_length=16, choices=Category.choices)
    description = models.CharField(max_length=200)
    amount = models.DecimalField(
        max_digits=16,
        decimal_places=2,
        validators=[MinValueValidator(0.01)],
        help_text="Enter the business expense amount in INR.",
    )
    reference = models.CharField(max_length=100, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-created_at", "id"]
        indexes = [
            models.Index(fields=["tenant", "date"], name="expense_tenant_date_idx")
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="operating_expense_amount_positive",
            )
        ]

    def __str__(self):
        return f"{self.get_category_display()}: {self.amount} INR"


class BankMatch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)
    account_label = models.CharField(max_length=80)
    reference = models.CharField(max_length=100)
    statement_date = models.DateField()
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    customer_payment = models.OneToOneField(
        "payments.Payment", null=True, blank=True, on_delete=models.PROTECT
    )
    supplier_payment = models.OneToOneField(
        "purchasing.SupplierPayment", null=True, blank=True, on_delete=models.PROTECT
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                "tenant",
                models.functions.Lower("account_label"),
                models.functions.Lower("reference"),
                name="bank_match_reference_unique",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        customer_payment__isnull=False,
                        supplier_payment__isnull=True,
                        amount__gt=0,
                    )
                    | models.Q(
                        customer_payment__isnull=True,
                        supplier_payment__isnull=False,
                        amount__lt=0,
                    )
                ),
                name="bank_match_direction_valid",
            ),
        ]
