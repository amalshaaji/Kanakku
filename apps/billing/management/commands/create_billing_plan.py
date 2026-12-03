import uuid

from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.audit.services import record_event
from apps.billing.models import BillingPlan
from apps.billing.provider import BillingUnavailable
from apps.billing.services import validate_plan


class Command(BaseCommand):
    help = "Create an immutable monthly-plan version on a trusted operator host."

    def add_arguments(self, parser):
        parser.add_argument("--actor", type=uuid.UUID, required=True)
        parser.add_argument("--code", required=True)
        parser.add_argument("--name", required=True)
        parser.add_argument("--amount-paise", type=int, required=True)
        parser.add_argument("--cycles", type=int, required=True)
        parser.add_argument("--razorpay-plan-id", required=True)
        parser.add_argument("--invoice-limit", type=int)
        parser.add_argument("--internal-users", type=int)
        parser.add_argument("--owner-admin-only", action="store_true")
        parser.add_argument("--publish", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        actor = (
            get_user_model()
            .objects.filter(
                pk=options["actor"], is_active=True, is_staff=True, is_superuser=True
            )
            .first()
        )
        if (
            not actor
            or not EmailAddress.objects.filter(
                user=actor, email__iexact=actor.email, verified=True
            ).exists()
            or not Authenticator.objects.filter(user=actor, type="totp").exists()
        ):
            raise CommandError(
                "An active, verified platform administrator "
                "with enrolled MFA is required."
            )
        plan = BillingPlan(
            code=options["code"],
            name=options["name"],
            amount_paise=options["amount_paise"],
            billing_cycles=options["cycles"],
            razorpay_plan_id=options["razorpay_plan_id"],
            monthly_invoice_limit=options["invoice_limit"],
            internal_user_limit=options["internal_users"],
            owner_admin_only=options["owner_admin_only"],
            mode=settings.RAZORPAY_MODE,
            published=options["publish"],
        )
        try:
            plan.full_clean()
            if plan.published:
                validate_plan(plan)
        except (ValidationError, BillingUnavailable):
            raise CommandError(
                "Plan validation failed. Check its unique code, positive price, "
                "cycles, limits and provider configuration."
            ) from None
        plan.save()
        record_event(
            tenant=None,
            actor=actor,
            action="billing.plan_created",
            entity_type="billing_plan",
            entity_id=plan.pk,
            metadata={
                "code": plan.code,
                "mode": plan.mode,
                "published": plan.published,
            },
        )
        self.stdout.write("Monthly plan created.")
