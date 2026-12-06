import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.billing.models import CheckoutOrder
from apps.billing.standard import ProviderAuthError, reconcile_order


class Command(BaseCommand):
    help = "Recover one explicitly reviewed one-time checkout using its provider order."

    def add_arguments(self, parser):
        parser.add_argument("--order", type=uuid.UUID, required=True)
        parser.add_argument("--provider-id", required=True)
        parser.add_argument("--actor", type=uuid.UUID, required=True)

    def handle(self, *args, **options):
        try:
            actor = get_user_model().objects.get(pk=options["actor"])
            order = reconcile_order(
                options["order"], provider_id=options["provider_id"], actor=actor
            )
        except (
            get_user_model().DoesNotExist,
            CheckoutOrder.DoesNotExist,
            PermissionDenied,
            ValidationError,
            ProviderAuthError,
            RuntimeError,
        ):
            raise CommandError("Provider order could not be verified.") from None
        self.stdout.write(
            "Captured payment verified."
            if order.paid_at
            else "Order verified; not paid."
        )
