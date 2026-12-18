import uuid

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.audit.services import record_event
from apps.catalog.models import StorefrontOrder, StorefrontShipment
from apps.catalog.permissions import tenant_permission_required
from apps.sales.forms import StyledForm
from apps.sales.services import require_financial_permission
from apps.tenants.models import Tenant

TRACKING_SALT = "catalog.storefront.tracking"
Status = StorefrontShipment.Status
TRANSITIONS = {
    Status.SHIPPED: (Status.SHIPPED, Status.DELIVERED, Status.RETURNED),
    Status.DELIVERED: (Status.DELIVERED, Status.RETURNED),
    Status.RETURNED: (Status.RETURNED,),
}


class ShipmentForm(StyledForm):
    courier = forms.CharField(max_length=100)
    tracking_number = forms.CharField(max_length=100)
    status = forms.ChoiceField()

    def __init__(self, *args, shipment, reversed_dispatch=False, **kwargs):
        initial = (
            {
                field: getattr(shipment, field)
                for field in ("courier", "tracking_number", "status")
            }
            if shipment
            else {"status": Status.SHIPPED}
        )
        super().__init__(*args, initial=initial, **kwargs)
        stages = TRANSITIONS[shipment.status] if shipment else (Status.SHIPPED,)
        if reversed_dispatch:
            stages = (Status.RETURNED,)
            self.initial["status"] = Status.RETURNED
        self.fields["status"].choices = [(stage, stage.label) for stage in stages]


def tracking_path(order):
    token = signing.dumps(str(order.pk), salt=TRACKING_SALT)
    return reverse("storefront_tracking", args=[order.tenant.slug, token])


@never_cache
@require_GET
def track_order(request, shop_slug, token):
    try:
        order_id = uuid.UUID(signing.loads(token, salt=TRACKING_SALT))
    except (signing.BadSignature, ValueError, TypeError, AttributeError) as error:
        raise Http404 from error
    order = get_object_or_404(
        StorefrontOrder.objects.select_related(
            "tenant", "dispatch__shipment", "dispatch__reversal"
        ),
        pk=order_id,
        tenant__slug=shop_slug,
        tenant__status=Tenant.Status.ACTIVE,
    )
    response = render(
        request,
        "catalog/tracking.html",
        {
            "shop": order.tenant,
            "reference": order.pk,
            "order_status": order.get_status_display(),
            "shipment": getattr(order.dispatch, "shipment", None),
            "reversed_dispatch": order.dispatch_id
            and hasattr(order.dispatch, "reversal"),
        },
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex"
    return response


@login_required
@tenant_permission_required("inventory.manage")
@require_POST
def update_tracking(request, order_id):
    try:
        save_tracking(request, order_id)
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    else:
        messages.success(request, "Courier tracking updated.")
    return redirect("catalog:order_detail", order_id=order_id)


@transaction.atomic
def save_tracking(request, order_id):
    tenant = require_financial_permission(
        tenant=request.tenant, actor=request.user, permission="inventory.manage"
    )
    order = get_object_or_404(
        StorefrontOrder.objects.select_for_update(), tenant=tenant, pk=order_id
    )
    if order.status != StorefrontOrder.Status.DISPATCHED or not order.dispatch_id:
        raise ValidationError("Post a stock dispatch before adding courier details.")
    shipment = StorefrontShipment.objects.filter(dispatch_id=order.dispatch_id).first()
    form = ShipmentForm(
        request.POST,
        shipment=shipment,
        reversed_dispatch=hasattr(order.dispatch, "reversal"),
    )
    if not form.is_valid():
        raise ValidationError(
            "Enter a courier, tracking number, and valid shipment status."
        )
    previous = shipment.status if shipment else None
    shipment, _ = StorefrontShipment.objects.update_or_create(
        dispatch_id=order.dispatch_id, defaults=form.cleaned_data
    )
    record_event(
        tenant=tenant,
        actor=request.user,
        action="storefront.shipment_updated",
        entity_type="storefront_order",
        entity_id=order.pk,
        correlation_id=request.request_id,
        metadata={"previous_status": previous, "status": shipment.status},
    )
