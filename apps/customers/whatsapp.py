import os

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.audit.services import record_event
from apps.customers import whatsapp_provider as provider
from apps.customers.models import (
    CommunicationConsent,
    Customer,
    CustomerQuote,
    WhatsAppDelivery,
)
from apps.customers.permissions import tenant_permission_required
from apps.sales.models import Invoice
from apps.sales.selectors import with_balances
from apps.sales.services import require_financial_permission, today_for

Kind = WhatsAppDelivery.Kind
Status = WhatsAppDelivery.Status
SERVICE_CONSENT = {
    "channel": CommunicationConsent.Channel.WHATSAPP,
    "purpose": CommunicationConsent.Purpose.SERVICE,
}
LINK_SALT = "customers.whatsapp.service"


def latest_consent(customer):
    return (
        customer.communication_consents.filter(**SERVICE_CONSENT)
        .order_by("-pk")
        .first()
    )


def permitted(customer, destination):
    consent = latest_consent(customer)
    return (
        customer.status == Customer.Status.ACTIVE
        and provider.valid_phone(destination)
        and consent is not None
        and consent.allows(customer)
        and consent.destination == destination
    )


@login_required
@tenant_permission_required("customers.manage")
@require_POST
def send_quote(request, quote_id):
    return send_document(request, Kind.QUOTE, quote_id)


@login_required
@tenant_permission_required("invoices.manage")
@require_POST
def send_reminder(request, invoice_id):
    return send_document(request, Kind.REMINDER, invoice_id)


def document_for(tenant, kind, document_id):
    if kind == Kind.QUOTE:
        return get_object_or_404(
            CustomerQuote.objects.select_related("customer"),
            pk=document_id,
            customer__tenant=tenant,
        )
    return get_object_or_404(
        with_balances(Invoice.objects.select_related("customer")),
        pk=document_id,
        tenant=tenant,
        customer__tenant=tenant,
    )


def eligible(document, kind, today):
    if kind == Kind.QUOTE:
        return (
            document.status == CustomerQuote.Status.OPEN
            and document.valid_until >= today
        )
    return (
        document.state == Invoice.State.ISSUED
        and document.kind == Invoice.Kind.INVOICE
        and document.outstanding_amount > 0
    )


def send_document(request, kind, document_id):
    tenant = request.tenant
    is_quote = kind == Kind.QUOTE
    permission = "customers.manage" if is_quote else "invoices.manage"
    document = document_for(tenant, kind, document_id)
    back = (
        redirect("customers:quote_detail", quote_id=document_id)
        if is_quote
        else redirect("sales:detail", invoice_id=document_id)
    )
    if not provider.enabled() or not provider.template_for(kind):
        messages.error(request, "WhatsApp is not configured for this document.")
        return back
    with transaction.atomic():
        require_financial_permission(
            tenant=tenant, actor=request.user, permission=permission
        )
        document = document_for(tenant, kind, document_id)
        today = today_for(tenant)
        destination = document.customer.phone.strip()
        if not eligible(document, kind, today):
            messages.error(
                request, "This document is no longer eligible for WhatsApp delivery."
            )
            return back
        if not permitted(document.customer, destination):
            messages.error(
                request,
                "Record WhatsApp service consent for the customer's current "
                "international phone number.",
            )
            return back
        delivery, created = WhatsAppDelivery.objects.get_or_create(
            customer=document.customer,
            kind=kind,
            document_id=document_id,
            business_date=today,
            defaults={"destination": destination, "requested_by": request.user},
        )
        if created:
            transaction.on_commit(lambda: dispatch(request, delivery, permission))
        else:
            messages.info(
                request,
                "A WhatsApp attempt is already recorded for this document today.",
            )
    return back


@transaction.atomic
def dispatch(request, delivery, permission):
    tenant = require_financial_permission(
        tenant=request.tenant, actor=request.user, permission=permission
    )
    customer = Customer.objects.select_for_update().get(
        pk=delivery.customer_id, tenant=tenant
    )
    document = document_for(tenant, delivery.kind, delivery.document_id)
    if not permitted(customer, delivery.destination) or not eligible(
        document, delivery.kind, today_for(tenant)
    ):
        delivery.status = Status.SKIPPED
        messages.info(
            request,
            "WhatsApp skipped because consent or document eligibility changed.",
        )
    else:
        is_quote = delivery.kind == Kind.QUOTE
        amount = document.total if is_quote else document.outstanding_amount
        date = document.valid_until if is_quote else document.due_date
        token = signing.dumps(str(delivery.pk), salt=LINK_SALT)
        variables = {
            "1": " ".join(tenant.name.split()),
            "2": " ".join((document.title if is_quote else document.number).split()),
            "3": f"{document.currency} {amount:.2f}",
            "4": date.strftime("%d %b %Y"),
            "5": token,
        }
        delivery.provider_id, delivery.status = provider.submit(
            delivery.kind, delivery.destination, variables
        )
        messages.info(request, f"WhatsApp status: {delivery.get_status_display()}.")
    delivery.save(update_fields=["provider_id", "status"])


@login_required
@tenant_permission_required("customers.manage")
@require_POST
def refresh_status(request, delivery_id):
    delivery = get_object_or_404(
        WhatsAppDelivery, pk=delivery_id, customer__tenant=request.tenant
    )
    if provider.enabled() and delivery.provider_id:
        status = provider.fetch_status(delivery.provider_id)
        if status:
            WhatsAppDelivery.objects.filter(
                pk=delivery.pk, status=delivery.status
            ).update(status=status)
        else:
            messages.error(request, "WhatsApp status could not be refreshed.")
    return redirect("customers:timeline", customer_id=delivery.customer_id)


@login_required
@tenant_permission_required("business.manage")
@require_POST
def test_send(request):
    if not request.user.is_staff:
        raise PermissionDenied
    number = os.environ.get("TWILIO_WHATSAPP_TEST_TO", "")
    if not (
        provider.enabled()
        and provider.template_for("test")
        and provider.valid_phone(number)
    ):
        messages.error(
            request,
            "Configure an approved test template and operator test number first.",
        )
    elif cache.add(f"whatsapp-test:{request.tenant.pk}", True, timeout=60):
        _, status = provider.submit("test", number)
        messages.info(request, f"WhatsApp test status: {Status(status).label}.")
    else:
        messages.info(request, "Wait one minute before sending another WhatsApp test.")
    return redirect("customers:list")


def signed_delivery(token):
    try:
        delivery_id = signing.loads(token, salt=LINK_SALT)
    except signing.BadSignature as error:
        raise Http404 from error
    return get_object_or_404(
        WhatsAppDelivery.objects.select_related("customer__tenant"),
        pk=delivery_id,
        status__in=[
            Status.PENDING,
            Status.SUBMITTED,
            Status.SENT,
            Status.DELIVERED,
            Status.READ,
            Status.FAILED,
        ],
    )


def public_response(request, context):
    response = render(request, "customers/whatsapp_public.html", context)
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@never_cache
@require_GET
def public_message(request, token):
    delivery = signed_delivery(token)
    quote = None
    customer = delivery.customer
    if delivery.kind == Kind.QUOTE and customer.phone.strip() == delivery.destination:
        quote = (
            CustomerQuote.objects.filter(
                pk=delivery.document_id,
                customer=customer,
                valid_until__gte=today_for(customer.tenant),
            )
            .prefetch_related("lines")
            .first()
        )
    return public_response(request, {"quote": quote, "token": token})


@never_cache
@require_POST
def opt_out(request, token):
    delivery = signed_delivery(token)
    with transaction.atomic():
        customer = Customer.objects.select_for_update().get(pk=delivery.customer_id)
        if customer.phone.strip() == delivery.destination:
            consent = latest_consent(customer)
            if consent and consent.allows(customer):
                withdrawal = CommunicationConsent.objects.create(
                    customer=customer,
                    decision=CommunicationConsent.Decision.WITHDRAWN,
                    destination=delivery.destination,
                    source="WhatsApp opt-out link",
                    **SERVICE_CONSENT,
                )
                record_event(
                    tenant=customer.tenant,
                    actor=None,
                    action="customer.communication_consent_recorded",
                    entity_type="customer",
                    entity_id=customer.pk,
                    metadata={
                        "consent_id": withdrawal.pk,
                        **SERVICE_CONSENT,
                        "decision": withdrawal.decision,
                    },
                )
    return public_response(request, {"confirmed": True})
