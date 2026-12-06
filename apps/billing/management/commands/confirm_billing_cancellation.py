import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.billing.cancellation import confirm_cancellation
from apps.billing.models import Subscription
from apps.billing.provider import BillingUnavailable


class Command(BaseCommand):
    help = "Record a merchant-dashboard cancellation check after an uncertain response."

    def add_arguments(self, parser):
        parser.add_argument("--subscription", type=uuid.UUID, required=True)
        parser.add_argument("--actor", type=uuid.UUID, required=True)
        parser.add_argument("--provider-confirmed", action="store_true", required=True)

    def handle(self, *args, **options):
        try:
            actor = get_user_model().objects.get(pk=options["actor"])
            confirm_cancellation(
                subscription_id=options["subscription"],
                actor=actor,
                provider_confirmed=options["provider_confirmed"],
            )
        except (
            get_user_model().DoesNotExist,
            Subscription.DoesNotExist,
            PermissionDenied,
            ValidationError,
            BillingUnavailable,
        ):
            raise CommandError(
                "Cancellation recovery could not be confirmed."
            ) from None
        self.stdout.write("Operator cancellation confirmation recorded.")
