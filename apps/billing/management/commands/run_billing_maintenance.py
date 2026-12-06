import json
import logging

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.billing.maintenance import run_maintenance
from apps.billing.provider import BillingUnavailable


class Command(BaseCommand):
    help = "Process events, refresh subscriptions and recover captured one-time orders."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50)

    def handle(self, *args, **options):
        try:
            counts = run_maintenance(options["limit"])
        except (ValidationError, BillingUnavailable):
            raise CommandError("Check billing configuration and batch size.") from None
        self.stdout.write(json.dumps(counts, sort_keys=True))
        if counts["failures"]:
            logging.getLogger("kanakkupro.billing").error("billing_maintenance_failed")
            raise CommandError("Billing records need retry or operator review.")
