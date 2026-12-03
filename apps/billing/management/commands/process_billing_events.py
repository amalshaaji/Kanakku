from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import F
from django.utils import timezone

from apps.billing.models import BillingEvent
from apps.billing.provider import BillingUnavailable
from apps.billing.services import process_event


class Command(BaseCommand):
    help = "Process a bounded batch of durable Razorpay events; emits counts only."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50)

    def handle(self, *args, **options):
        limit = options["limit"]
        if not 1 <= limit <= 100:
            raise CommandError("Use a batch size from 1 to 100.")
        ids = list(
            BillingEvent.objects.filter(
                mode=settings.RAZORPAY_MODE, processed_at__isnull=True
            )
            .order_by(F("last_attempted_at").asc(nulls_first=True), "received_at")
            .values_list("pk", flat=True)[:limit]
        )
        failed = 0
        for event_id in ids:
            BillingEvent.objects.filter(pk=event_id).update(
                last_attempted_at=timezone.now()
            )
            try:
                process_event(event_id)
            except BillingUnavailable:
                failed += 1
        self.stdout.write(f"Processed: {len(ids) - failed}; pending review: {failed}.")
        if failed:
            raise CommandError("Some billing events need retry or operator review.")
