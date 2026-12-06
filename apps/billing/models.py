import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q


class Mode(models.TextChoices):
    TEST = "test", "Test"
    LIVE = "live", "Live"


class BillingPlan(models.Model):
    code = models.SlugField(unique=True)
    name = models.CharField(max_length=100)
    mode = models.CharField(max_length=4, choices=Mode.choices, default=Mode.TEST)
    razorpay_plan_id = models.CharField(
        max_length=80,
        null=True,
        blank=True,
        validators=[RegexValidator(r"\Aplan_[A-Za-z0-9]{1,75}\Z")],
    )
    amount_paise = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    billing_cycles = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(1200)]
    )
    monthly_invoice_limit = models.PositiveIntegerField(null=True, blank=True)
    internal_user_limit = models.PositiveIntegerField(null=True, blank=True)
    owner_admin_only = models.BooleanField(default=False)
    published = models.BooleanField(default=False)
    visible = models.BooleanField(default=False)
    provisioning_started_at = models.DateTimeField(null=True, blank=True)

    @property
    def monthly_price(self):
        from decimal import Decimal

        return Decimal(self.amount_paise) / 100

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(internal_user_limit__isnull=True)
                | Q(internal_user_limit__gte=1),
                name="billing_internal_user_limit_valid",
            ),
            models.CheckConstraint(
                condition=Q(published=False)
                | (Q(razorpay_plan_id__isnull=False) & ~Q(razorpay_plan_id="")),
                name="billing_published_plan_has_provider",
            ),
            models.UniqueConstraint(
                fields=["mode", "razorpay_plan_id"], name="billing_plan_provider_unique"
            ),
            models.CheckConstraint(
                condition=Q(amount_paise__gt=0), name="billing_price_positive"
            ),
            models.CheckConstraint(
                condition=Q(billing_cycles__gte=1, billing_cycles__lte=1200),
                name="billing_cycles_valid",
            ),
            models.CheckConstraint(
                condition=Q(mode__in=["test", "live"]), name="billing_plan_mode_valid"
            ),
        ]


class PlanSelection(models.Model):
    tenant = models.OneToOneField("tenants.Tenant", on_delete=models.PROTECT)
    plan = models.ForeignKey(BillingPlan, on_delete=models.PROTECT)
    selected_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    selected_at = models.DateTimeField(auto_now=True)


class CheckoutOrder(models.Model):
    """One-time payments; never confer recurring subscription entitlements."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    plan = models.ForeignKey(BillingPlan, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    mode = models.CharField(max_length=4, choices=Mode.choices)
    amount = models.PositiveIntegerField(validators=[MinValueValidator(100)])
    currency = models.CharField(max_length=3, default="INR")
    provider_id = models.CharField(max_length=80, unique=True, null=True)
    payment_id = models.CharField(max_length=80, unique=True, null=True)
    signature_verified_at = models.DateTimeField(null=True)
    paid_at = models.DateTimeField(null=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gte=100), name="checkout_min_amount"
            ),
            models.CheckConstraint(
                condition=Q(mode__in=["test", "live"]), name="checkout_mode_valid"
            ),
        ]


class Subscription(models.Model):
    class Status(models.TextChoices):
        CREATING = "creating", "Checkout being prepared"
        CREATED = "created", "Awaiting authorisation"
        AUTHENTICATED = "authenticated", "Authorised; awaiting activation"
        ACTIVE = "active", "Active"
        PENDING = "pending", "Payment pending"
        HALTED = "halted", "Payment failed"
        CANCELLED = "cancelled", "Cancelled"
        COMPLETED = "completed", "Completed"
        EXPIRED = "expired", "Expired"
        PAUSED = "paused", "Paused"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.OneToOneField("tenants.Tenant", on_delete=models.PROTECT)
    plan = models.ForeignKey(BillingPlan, on_delete=models.PROTECT)
    provider_id = models.CharField(max_length=80, null=True, blank=True, unique=True)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.CREATING
    )
    current_start = models.DateTimeField(null=True, blank=True)
    current_end = models.DateTimeField(null=True, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_attempted_at = models.DateTimeField(null=True, blank=True)
    paid_cycles = models.PositiveSmallIntegerField(default=0)
    cancellation_requested_at = models.DateTimeField(null=True, blank=True)
    cancellation_confirmed_at = models.DateTimeField(null=True, blank=True)
    cancellation_effective_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(cancellation_confirmed_at__isnull=True)
                | Q(
                    cancellation_requested_at__isnull=False,
                    cancellation_effective_at__isnull=False,
                ),
                name="billing_cancellation_has_request",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "creating",
                        "created",
                        "authenticated",
                        "active",
                        "pending",
                        "halted",
                        "cancelled",
                        "completed",
                        "expired",
                        "paused",
                    ]
                ),
                name="billing_subscription_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(current_start__isnull=True)
                | Q(current_end__isnull=True)
                | Q(current_end__gt=models.F("current_start")),
                name="billing_subscription_period_valid",
            ),
        ]


class BillingEvent(models.Model):
    mode = models.CharField(max_length=4, choices=Mode.choices)
    provider_event_id = models.CharField(max_length=100)
    provider_subscription_id = models.CharField(max_length=80)
    event_type = models.CharField(max_length=60)
    body_sha256 = models.CharField(max_length=64)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    last_attempted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["mode", "provider_event_id"], name="billing_event_unique"
            ),
            models.CheckConstraint(
                condition=Q(mode__in=["test", "live"]), name="billing_event_mode_valid"
            ),
        ]
        indexes = [
            models.Index(
                fields=["processed_at", "received_at"], name="billing_event_pending_idx"
            )
        ]


class BillingMaintenance(models.Model):
    """A small per-mode heartbeat; never stores provider responses or secrets."""

    mode = models.CharField(max_length=4, choices=Mode.choices, primary_key=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    succeeded_at = models.DateTimeField(null=True, blank=True)
    failures = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(mode__in=["test", "live"]),
                name="billing_maintenance_mode_valid",
            ),
        ]
