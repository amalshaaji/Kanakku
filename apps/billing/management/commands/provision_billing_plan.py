import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.billing.models import BillingPlan
from apps.billing.plans import provision_plan, publish_plan, recover_plan
from apps.billing.provider import BillingUnavailable


class Command(BaseCommand):
    help = (
        "Create a monthly Razorpay plan, or recover its uncertain provider reference."
    )

    def add_arguments(self, parser):
        parser.add_argument("--actor", type=uuid.UUID, required=True)
        parser.add_argument("--code", required=True)
        parser.add_argument("--provider-id")
        parser.add_argument("--publish", action="store_true")

    def handle(self, *args, **options):
        try:
            actor = get_user_model().objects.get(pk=options["actor"])
            plan = BillingPlan.objects.get(code=options["code"])
            if options["provider_id"]:
                plan = recover_plan(
                    plan_id=plan.pk, provider_id=options["provider_id"], actor=actor
                )
            else:
                plan = provision_plan(plan_id=plan.pk, actor=actor)
            if options["publish"]:
                publish_plan(plan_id=plan.pk, actor=actor)
        except (
            get_user_model().DoesNotExist,
            BillingPlan.DoesNotExist,
            PermissionDenied,
        ):
            raise CommandError(
                "A valid plan and authorised platform operator are required."
            ) from None
        except (ValidationError, BillingUnavailable):
            raise CommandError(
                "Plan provisioning failed or requires reference recovery. "
                "Check configuration and the provider console before retrying."
            ) from None
        self.stdout.write(
            "Razorpay plan verified."
            + (" Published." if options["publish"] else " Not published.")
        )
