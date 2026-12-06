from django.db.models import Count, Q

from apps.billing.models import BillingMaintenance, Subscription
from apps.tenants.models import Tenant


def with_platform_overview(admin_index):
    def index(request, extra_context=None):
        if not (
            request.user.is_superuser
            and getattr(request, "privileged_admin_access", False)
        ):
            return admin_index(request, extra_context)

        workspaces = Tenant.objects.aggregate(
            total=Count("pk"),
            active=Count("pk", filter=Q(status=Tenant.Status.ACTIVE)),
            suspended=Count("pk", filter=Q(status=Tenant.Status.SUSPENDED)),
        )
        subscriptions = (
            Subscription.objects.values("plan__mode", "status")
            .annotate(count=Count("pk"))
            .order_by("plan__mode", "status")
        )
        return admin_index(
            request,
            {
                **(extra_context or {}),
                "platform_workspaces": workspaces,
                "platform_subscriptions": list(subscriptions),
                "platform_maintenance": list(
                    BillingMaintenance.objects.order_by("mode")
                ),
            },
        )

    return index
