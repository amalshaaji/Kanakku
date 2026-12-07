from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class LiveEvent(models.Model):
    """Tenant-scoped change notification consumed by short-polling clients."""

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE)
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="live_events",
    )
    kind = models.CharField(max_length=64)
    object_type = models.CharField(max_length=32, blank=True)
    object_id = models.CharField(max_length=64, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        indexes = [
            models.Index(
                fields=["tenant", "id"], name="live_event_tenant_id_idx"
            ),
            models.Index(
                fields=["recipient", "id"], name="live_event_recipient_id_idx"
            ),
        ]


class RecordPresence(models.Model):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    object_type = models.CharField(max_length=24)
    object_id = models.CharField(max_length=64)
    viewing = models.BooleanField(default=True)
    editing = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "user", "object_type", "object_id"],
                name="live_presence_user_record_uniq",
            )
        ]
        indexes = [
            models.Index(
                fields=["tenant", "object_type", "object_id", "updated_at"],
                name="live_presence_record_idx",
            )
        ]

    @classmethod
    def active_since(cls):
        return timezone.now() - timedelta(seconds=35)
