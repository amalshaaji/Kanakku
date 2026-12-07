from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from apps.catalog.models import CatalogItem
from apps.inventory.models import StockBalance
from apps.live.models import LiveEvent, RecordPresence
from apps.tenants.permissions import membership_has_permission


def _event_data(event):
    return {
        "id": event.id,
        "kind": event.kind,
        "object_type": event.object_type,
        "object_id": event.object_id,
        "payload": event.payload,
        "created_at": event.created_at.isoformat(),
    }


@login_required
@require_GET
def poll(request):
    tenant = request.tenant
    if tenant is None:
        return JsonResponse({"error": "workspace_required"}, status=403)
    raw_after = request.GET.get("after")
    if raw_after is None:
        cursor = (
            LiveEvent.objects.filter(tenant=tenant)
            .order_by("-id")
            .values_list("id", flat=True)
            .first()
            or 0
        )
        events = []
    else:
        try:
            after = max(0, int(raw_after))
        except (TypeError, ValueError):
            return JsonResponse({"error": "invalid_cursor"}, status=400)
        event_batch = list(
            LiveEvent.objects.filter(tenant=tenant, id__gt=after)
            .filter(Q(recipient__isnull=True) | Q(recipient=request.user))
            .order_by("id")[:50]
        )
        cursor = event_batch[-1].id if event_batch else after
        permission_by_kind = {
            "invoice": "invoices.view",
            "payment": "payments.view",
            "inventory": "inventory.view",
        }
        events = [
            event
            for event in event_batch
            if (required := permission_by_kind.get(event.kind.split(".", 1)[0]))
            and membership_has_permission(request.tenant_membership, required)
        ]

    stock = {}
    if (
        request.GET.get("stock") == "1"
        and membership_has_permission(request.tenant_membership, "inventory.view")
    ):
        stock_rows = StockBalance.objects.filter(
            tenant=tenant, warehouse__active=True, item__active=True
        ).values("item_id", "warehouse_id", "quantity", "reorder_point")
        for row in stock_rows:
            item_id = str(row["item_id"])
            stock.setdefault(item_id, {})[str(row["warehouse_id"])] = {
                "quantity": str(row["quantity"]),
                "reorder_point": str(row["reorder_point"]),
            }
        for item_id in CatalogItem.objects.filter(
            tenant=tenant, active=True, kind=CatalogItem.Kind.PRODUCT
        ).values_list("id", flat=True):
            stock.setdefault(str(item_id), {})

    snapshot = None
    if request.GET.get("snapshot") == "1" and membership_has_permission(
        request.tenant_membership, "invoices.view"
    ):
        from apps.live.selectors import dashboard_snapshot

        snapshot = {
            key: value.isoformat() if hasattr(value, "isoformat") else str(value)
            for key, value in dashboard_snapshot(tenant).items()
        }

    return JsonResponse(
        {
            "cursor": cursor,
            "snapshot": snapshot,
            "events": [_event_data(event) for event in events],
            "stock": stock,
        }
    )


@login_required
@require_POST
def presence(request):
    tenant = request.tenant
    if tenant is None or not request.user.is_active:
        return JsonResponse({"error": "workspace_required"}, status=403)
    object_type = request.POST.get("object_type", "")
    object_id = request.POST.get("object_id", "")
    editing = request.POST.get("editing") == "1"
    if object_type == "invoice":
        from apps.sales.models import Invoice

        allowed = Invoice.objects.filter(tenant=tenant, pk=object_id).exists()
        view_permission, edit_permission = "invoices.view", "invoices.manage"
    elif object_type == "customer":
        from apps.customers.models import Customer

        allowed = Customer.objects.filter(tenant=tenant, pk=object_id).exists()
        view_permission, edit_permission = "customers.view", "customers.manage"
    else:
        return JsonResponse({"error": "unsupported_record"}, status=400)

    from apps.tenants.permissions import membership_has_permission

    if not allowed or not membership_has_permission(
        request.tenant_membership, view_permission
    ):
        return JsonResponse({"error": "record_unavailable"}, status=404)
    if editing and not membership_has_permission(
        request.tenant_membership, edit_permission
    ):
        return JsonResponse({"error": "edit_not_allowed"}, status=403)

    identity = {
        "tenant": tenant,
        "user": request.user,
        "object_type": object_type,
        "object_id": str(object_id),
    }
    viewing = request.POST.get("viewing", "1") == "1"
    if viewing:
        RecordPresence.objects.update_or_create(
            **identity, defaults={"viewing": True, "editing": editing}
        )
    else:
        RecordPresence.objects.filter(**identity).delete()
    peers = list(
        RecordPresence.objects.filter(
            tenant=tenant,
            object_type=object_type,
            object_id=str(object_id),
            viewing=True,
            updated_at__gte=RecordPresence.active_since(),
        )
        .exclude(user=request.user)
        .values_list("user__first_name", "user__email", "editing")[:10]
    )
    return JsonResponse(
        {
            "editors": [
                name or email.split("@", 1)[0]
                for name, email, editing in peers
                if editing
            ],
            "viewers": [
                name or email.split("@", 1)[0]
                for name, email, editing in peers
                if not editing
            ],
        }
    )


@require_GET
def public_invoice(request, token):
    from apps.sales.models import Invoice

    invoice = get_object_or_404(
        Invoice.objects.prefetch_related("lines"),
        public_token=token,
        state=Invoice.State.ISSUED,
        kind=Invoice.Kind.INVOICE,
    )
    if invoice.public_viewed_at is None:
        viewed_at = timezone.now()
        updated = Invoice.objects.filter(
            pk=invoice.pk, public_viewed_at__isnull=True
        ).update(public_viewed_at=viewed_at)
        if updated:
            invoice.public_viewed_at = viewed_at
            from apps.live.publisher import publish

            publish(
                tenant=invoice.tenant,
                kind="invoice.public_viewed",
                object_type="invoice",
                object_id=invoice.pk,
                payload={
                    "invoice_id": str(invoice.pk),
                    "viewed_at": viewed_at.isoformat(),
                },
            )
        else:
            invoice.refresh_from_db(fields=["public_viewed_at"])
    response = render(request, "sales/public_invoice.html", {"invoice": invoice})
    response["Cache-Control"] = "private, no-store"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@require_GET
def public_invoice_pdf(request, token):
    from apps.sales.models import Invoice
    from apps.sales.pdf import render_invoice_pdf

    invoice = get_object_or_404(
        Invoice.objects.prefetch_related("lines"),
        public_token=token,
        state=Invoice.State.ISSUED,
        kind=Invoice.Kind.INVOICE,
    )
    response = HttpResponse(
        render_invoice_pdf(invoice), content_type="application/pdf"
    )
    filename = invoice.number.replace("/", "-")
    response["Content-Disposition"] = f'inline; filename="{filename}.pdf"'
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
