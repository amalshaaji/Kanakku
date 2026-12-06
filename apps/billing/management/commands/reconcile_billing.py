import uuid

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import F
from django.utils import timezone

from apps.billing.models import Subscription
from apps.billing.provider import BillingUnavailable
from apps.billing.services import bind_provider_reference, reconcile


class Command(BaseCommand):
    help = "Re-fetch Razorpay state or recover an ambiguous creation reference."

    def add_arguments(self, parser):
        parser.add_argument("--subscription", type=uuid.UUID)
        parser.add_argument("--provider-id")
        parser.add_argument("--limit", type=int, default=50)

    def handle(self, *args, **options):
        if not 1 <= options["limit"] <= 100:
            raise CommandError("Use a batch size from 1 to 100.")
        if options["provider_id"]:
            if not options["subscription"]:
                raise CommandError(
                    "Reference recovery requires an explicit local subscription."
                )
            try:
                bind_provider_reference(options["subscription"], options["provider_id"])
            except (Subscription.DoesNotExist, BillingUnavailable):
                raise CommandError(
                    "Provider reference could not be verified."
                ) from None
            self.stdout.write("Provider reference verified and reconciled.")
            return
        query = Subscription.objects.filter(
            plan__mode=settings.RAZORPAY_MODE, provider_id__isnull=False
        )
        if options["subscription"]:
            query = query.filter(pk=options["subscription"])
        ids = list(
            query.order_by(
                F("last_attempted_at").asc(nulls_first=True), "pk"
            ).values_list("pk", flat=True)[: options["limit"]]
        )
        failed = 0
        for pk in ids:
            Subscription.objects.filter(pk=pk).update(last_attempted_at=timezone.now())
            try:
                reconcile(pk)
            except BillingUnavailable:
                failed += 1
        self.stdout.write(f"Verified: {len(ids) - failed}; pending review: {failed}.")
        if failed:
            raise CommandError("Some subscriptions could not be verified.")
