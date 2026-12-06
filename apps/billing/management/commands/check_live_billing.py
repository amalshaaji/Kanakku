import json

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from apps.billing.live import live_billing_readiness


class Command(BaseCommand):
    help = "Verify Live configuration, published plans and maintenance; never charges."

    def handle(self, *args, **options):
        try:
            result = live_billing_readiness()
        except DatabaseError:
            raise CommandError(
                "Live billing schema unavailable. Apply migrations and retry."
            ) from None
        self.stdout.write(json.dumps(result, sort_keys=True))
        if not result["ready"]:
            raise CommandError("Live billing setup is incomplete; review issue names.")
