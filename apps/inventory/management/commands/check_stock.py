from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.inventory.selectors import stock_discrepancies
from apps.tenants.models import Tenant


class Command(BaseCommand):
    help = "Read-only comparison of a business's stock balances and movement history."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True)

    def handle(self, *args, **options):
        try:
            tenant = Tenant.objects.get(pk=options["tenant"])
        except (Tenant.DoesNotExist, ValidationError) as error:
            raise CommandError("Unknown business.") from error
        errors = stock_discrepancies(tenant)
        if errors:
            raise CommandError("\n".join(errors[:50]))
        self.stdout.write("Stock balances and transfer history verified.")
