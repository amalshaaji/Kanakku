import uuid

from django.conf import settings
from django.db import models

from apps.tenants.models import Tenant


class Customer(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Archived"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="customers"
    )
    name = models.CharField(max_length=200)
    company_name = models.CharField(max_length=200, blank=True)
    email = models.EmailField(max_length=254, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    billing_address = models.TextField(max_length=1000, blank=True)
    country = models.CharField(max_length=2, blank=True)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.ACTIVE
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_customers",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_customers",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        indexes = [
            models.Index(fields=["tenant", "name"], name="customer_tenant_name_idx"),
            models.Index(
                fields=["tenant", "status"], name="customer_tenant_status_idx"
            ),
            models.Index(
                fields=["tenant", "created_at"], name="customer_tenant_created_idx"
            ),
        ]

    def __str__(self):
        return self.company_name or self.name


class CustomerNote(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="notes"
    )
    body = models.TextField(max_length=1000)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    due_on = models.DateField(null=True, blank=True)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="customer_follow_ups",
    )
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["customer", "completed_at", "due_on"],
                name="customer_follow_up_due_idx",
            ),
        ]


class CustomerQuote(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="quotes"
    )
    converted_invoice = models.OneToOneField(
        "sales.Invoice",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="originating_quote",
    )
    title = models.CharField(max_length=160)
    scope = models.TextField(max_length=2000)
    total = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=3)
    valid_until = models.DateField()
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.OPEN
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(total__gte=0, total__lte="9999999999999999.99"),
                name="customer_quote_total_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["open", "accepted", "declined"]),
                name="customer_quote_status_valid",
            ),
        ]


class CustomerQuoteLine(models.Model):
    quote = models.ForeignKey(
        CustomerQuote, on_delete=models.PROTECT, related_name="lines"
    )
    description = models.CharField(max_length=200)
    quantity = models.DecimalField(max_digits=10, decimal_places=4)
    unit_price = models.DecimalField(max_digits=14, decimal_places=4)
    total = models.DecimalField(max_digits=18, decimal_places=2)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0, unit_price__gte=0, total__gte=0),
                name="customer_quote_line_values_valid",
            )
        ]


class SalesLead(models.Model):
    class Stage(models.TextChoices):
        NEW = "new", "New"
        QUALIFIED = "qualified", "Qualified"
        QUOTED = "quoted", "Quoted"
        WON = "won", "Won"
        LOST = "lost", "Lost"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)
    customer = models.ForeignKey(
        Customer, null=True, blank=True, on_delete=models.PROTECT
    )
    quote = models.OneToOneField(
        CustomerQuote,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="deal",
    )
    name = models.CharField(max_length=200)
    email = models.EmailField(blank=True)
    notes = models.TextField(max_length=2000, blank=True)
    stage = models.CharField(max_length=12, choices=Stage.choices, default=Stage.NEW)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT
    )
    follow_up_on = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["tenant", "stage", "-updated_at"])]


class CommunicationConsent(models.Model):
    class Channel(models.TextChoices):
        EMAIL = "email", "Email"
        SMS = "sms", "SMS"
        WHATSAPP = "whatsapp", "WhatsApp"

    class Purpose(models.TextChoices):
        SERVICE = "service", "Quotes and invoice reminders"
        MARKETING = "marketing", "Marketing"

    class Decision(models.TextChoices):
        GRANTED = "granted", "Opted in"
        WITHDRAWN = "withdrawn", "Opted out"

    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="communication_consents"
    )
    channel = models.CharField(max_length=12, choices=Channel.choices)
    purpose = models.CharField(max_length=12, choices=Purpose.choices)
    decision = models.CharField(max_length=12, choices=Decision.choices)
    destination = models.CharField(max_length=254, blank=True)
    source = models.CharField(max_length=200)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT
    )
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["customer", "channel", "purpose", "-id"]),
        ]

    @classmethod
    def destination_for(cls, customer, channel):
        return (
            customer.email if channel == cls.Channel.EMAIL else customer.phone
        ).strip()

    @classmethod
    def latest_for(cls, customer):
        return (
            cls.objects.filter(customer=customer)
            .order_by("channel", "purpose", "-pk")
            .distinct("channel", "purpose")
        )

    def allows(self, customer):
        return (
            self.customer_id == customer.pk
            and self.decision == self.Decision.GRANTED
            and bool(self.destination)
            and self.destination == self.destination_for(customer, self.channel)
        )


class CustomerEmailDelivery(models.Model):
    class Kind(models.TextChoices):
        QUOTE = "quote", "Quote"
        REMINDER = "reminder", "Invoice reminder"
        CAMPAIGN = "campaign", "Marketing campaign"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending or unconfirmed"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        QUEUED = "queued", "Queued"
        SKIPPED = "skipped", "Skipped · consent or contact changed"

    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="email_deliveries"
    )
    kind = models.CharField(max_length=12, choices=Kind.choices)
    document_id = models.UUIDField()
    subject = models.CharField(max_length=255)
    destination = models.EmailField()
    business_date = models.DateField()
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING
    )
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    requested_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["customer", "kind", "document_id", "business_date"],
                name="customer_email_once_per_document_day",
            ),
        ]


class EmailCampaign(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)
    subject = models.CharField(max_length=200)
    body = models.TextField(max_length=10000)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)


class WhatsAppDelivery(models.Model):
    class Kind(models.TextChoices):
        QUOTE = "quote", "Quote"
        REMINDER = "reminder", "Invoice reminder"

    class Status(models.TextChoices):
        PENDING = "pending", "Unconfirmed"
        SUBMITTED = "submitted", "Submitted"
        SENT = "sent", "Sent"
        DELIVERED = "delivered", "Delivered"
        READ = "read", "Read"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="whatsapp_deliveries"
    )
    kind = models.CharField(max_length=12, choices=Kind.choices)
    document_id = models.UUIDField()
    destination = models.CharField(max_length=16)
    business_date = models.DateField()
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING
    )
    provider_id = models.CharField(max_length=34, blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    requested_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["customer", "kind", "document_id", "business_date"],
                name="customer_whatsapp_once_per_document_day",
            ),
        ]
