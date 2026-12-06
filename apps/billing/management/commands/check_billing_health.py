import json
import logging

from django.core.management.base import BaseCommand, CommandError

from apps.billing.maintenance import billing_health


class Command(BaseCommand):
    help = "Read-only, aggregate checks for stale billing work and uncertain requests."

    def add_arguments(self, parser):
        parser.add_argument("--max-age-minutes", type=int, default=60)

    def handle(self, *args, **options):
        if not 5 <= options["max_age_minutes"] <= 720:
            raise CommandError("Use a freshness threshold from 5 to 720 minutes.")
        result = billing_health(max_age_minutes=options["max_age_minutes"])
        self.stdout.write(json.dumps(result, sort_keys=True))
        if not result["healthy"]:
            logging.getLogger("kanakkupro.billing").error("billing_health_failed")
            raise CommandError("Billing maintenance needs operator attention.")
