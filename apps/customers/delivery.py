from smtplib import SMTPException

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.mail import send_mail
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from apps.customers.models import (
    CommunicationConsent,
    CustomerEmailDelivery,
    CustomerQuote,
)
from apps.customers.permissions import tenant_permission_required
from apps.sales.models import Invoice
from apps.sales.selectors import with_balances
from apps.sales.services import require_financial_permission, today_for

Kind = CustomerEmailDelivery.Kind
Status = CustomerEmailDelivery.Status


@login_required
@require_POST
@tenant_permission_required("customers.manage")
def send_quote(request, quote_id):
    return send_document(request, Kind.QUOTE, quote_id)


@login_required
@require_POST
@tenant_permission_required("invoices.manage")
def send_reminder(request, invoice_id):
    return send_document(request, Kind.REMINDER, invoice_id)


def send_document(request, kind, document_id):
    tenant = request.tenant
    is_quote = kind == Kind.QUOTE
    permission = "customers.manage" if is_quote else "invoices.manage"
    with transaction.atomic():
        require_financial_permission(
            tenant=tenant, actor=request.user, permission=permission
        )
        today = today_for(tenant)
        if is_quote:
            document = get_object_or_404(
                CustomerQuote.objects.select_related("customer"),
                pk=document_id,
                customer__tenant=tenant,
            )
            back = redirect("customers:quote_detail", quote_id=document_id)
            eligible = (
                document.status == CustomerQuote.Status.OPEN
                and document.valid_until >= today
            )
        else:
            document = get_object_or_404(
                with_balances(Invoice.objects.select_related("customer")),
                pk=document_id,
                tenant=tenant,
                customer__tenant=tenant,
            )
            back = redirect("sales:detail", invoice_id=document_id)
            eligible = (
                document.state == Invoice.State.ISSUED
                and document.kind == Invoice.Kind.INVOICE
                and document.outstanding_amount > 0
            )
        customer = document.customer
        if not eligible or customer.status != "active":
            messages.error(request, "This document is no longer eligible for email.")
            return back
        consent = (
            customer.communication_consents.filter(
                channel=CommunicationConsent.Channel.EMAIL,
                purpose=CommunicationConsent.Purpose.SERVICE,
            )
            .order_by("-pk")
            .first()
        )
        if not consent or not consent.allows(customer):
            messages.error(
                request, "Record email consent for quotes and invoice reminders first."
            )
            return back

        if is_quote:
            subject = f"Quote from {tenant.name}"
            lines = "\n".join(
                f"{line.description} × {line.quantity.normalize():f}: "
                f"{document.currency} {line.total:.2f}"
                for line in document.lines.all()
            )
            body = (
                f"{document.title}\n\n{document.scope}\n\n{lines}\n\n"
                f"Quoted total: {document.currency} {document.total:.2f}\n"
                f"Valid through: {document.valid_until:%d %b %Y}"
            )
        else:
            subject = f"Payment reminder for invoice {document.number}"
            body = (
                f"Invoice {document.number} from {tenant.name}\n\n"
                f"Outstanding balance: {document.currency} "
                f"{document.outstanding_amount:.2f}\n"
                f"Due date: {document.due_date:%d %b %Y}"
            )
        subject = " ".join(subject.split())
        delivery, created = CustomerEmailDelivery.objects.get_or_create(
            customer=customer,
            kind=kind,
            document_id=document_id,
            business_date=today,
            defaults={
                "subject": subject,
                "destination": consent.destination,
                "requested_by": request.user,
            },
        )
        if not created:
            messages.info(
                request, "An email attempt is already recorded for this document today."
            )
            return back

        transaction.on_commit(lambda: deliver(request, delivery, body))
    return back


def transmit(subject, body, destination):
    try:
        return send_mail(subject, body, None, [destination]) == 1
    except (SMTPException, OSError, ValueError):
        return False


def deliver(request, delivery, body):
    sent = transmit(delivery.subject, body, delivery.destination)
    delivery.status = Status.SENT if sent else Status.FAILED
    delivery.save(update_fields=["status"])
    if sent:
        messages.success(request, "Email sent.")
    else:
        messages.error(request, "Email could not be sent. Check the delivery history.")
