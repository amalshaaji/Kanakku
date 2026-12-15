from time import monotonic

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, OuterRef, Subquery
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit.services import record_event
from apps.customers.delivery import transmit
from apps.customers.models import (
    CommunicationConsent,
    Customer,
    CustomerEmailDelivery,
    EmailCampaign,
)
from apps.customers.permissions import tenant_permission_required
from apps.sales.forms import StyledForm
from apps.sales.services import require_financial_permission, today_for

Delivery = CustomerEmailDelivery
MARKETING_EMAIL = {
    "channel": CommunicationConsent.Channel.EMAIL,
    "purpose": CommunicationConsent.Purpose.MARKETING,
}
UNSUBSCRIBE_SALT = "customers.marketing-email.unsubscribe"


class CampaignForm(StyledForm):
    subject = forms.CharField(max_length=200)
    body = forms.CharField(
        label="Email message", max_length=10000, widget=forms.Textarea
    )

    def clean_subject(self):
        subject = self.cleaned_data["subject"]
        if "\n" in subject or "\r" in subject:
            raise forms.ValidationError("Enter the subject on one line.")
        return subject


def eligible_customers(campaign):
    latest = CommunicationConsent.objects.filter(
        customer_id=OuterRef("pk"), **MARKETING_EMAIL
    ).order_by("-pk")
    return (
        Customer.objects.filter(tenant=campaign.tenant, status=Customer.Status.ACTIVE)
        .exclude(email="")
        .annotate(
            consent_decision=Subquery(latest.values("decision")[:1]),
            consent_destination=Subquery(latest.values("destination")[:1]),
        )
        .filter(
            consent_decision=CommunicationConsent.Decision.GRANTED,
            email=F("consent_destination"),
        )
        .order_by("name", "pk")
    )


def campaign_deliveries(campaign):
    return Delivery.objects.filter(
        customer__tenant_id=campaign.tenant_id,
        kind=Delivery.Kind.CAMPAIGN,
        document_id=campaign.pk,
    )


@login_required
@tenant_permission_required("customers.manage")
@require_GET
def campaign_list(request):
    campaigns = EmailCampaign.objects.filter(tenant=request.tenant).order_by(
        "-created_at", "pk"
    )
    return render(
        request,
        "customers/campaign_list.html",
        {
            "page_obj": Paginator(campaigns, 25).get_page(request.GET.get("page")),
        },
    )


@login_required
@tenant_permission_required("customers.manage")
@require_http_methods(["GET", "POST"])
def campaign_detail(request, campaign_id=None):
    campaigns = EmailCampaign.objects.filter(tenant=request.tenant)
    campaign = get_object_or_404(campaigns, pk=campaign_id) if campaign_id else None
    form = CampaignForm(
        request.POST if request.method == "POST" else None,
        initial={"subject": campaign.subject, "body": campaign.body}
        if campaign
        else None,
    )
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            tenant = require_financial_permission(
                tenant=request.tenant, actor=request.user, permission="customers.manage"
            )
            if campaign:
                campaign = get_object_or_404(
                    campaigns.select_for_update(), pk=campaign_id
                )
                if campaign.started_at:
                    messages.error(
                        request,
                        "Sending has started. The campaign can no longer be edited.",
                    )
                    return redirect(
                        "customers:campaign_detail", campaign_id=campaign.pk
                    )
                campaign.subject = form.cleaned_data["subject"]
                campaign.body = form.cleaned_data["body"]
                campaign.save(update_fields=["subject", "body"])
            else:
                campaign = campaigns.create(tenant=tenant, **form.cleaned_data)
        return redirect("customers:campaign_detail", campaign_id=campaign.pk)
    context = {"campaign": campaign, "form": form, "test_email": request.user.email}
    if campaign and campaign.started_at:
        deliveries = campaign_deliveries(campaign)
        counts = {
            row["status"]: row["total"]
            for row in deliveries.values("status").annotate(total=Count("pk"))
        }
        context.update(
            counts=[
                (status.label, counts.get(status, 0)) for status in Delivery.Status
            ],
            remaining=counts.get(Delivery.Status.QUEUED, 0),
        )
    elif campaign:
        context["recipients"] = Paginator(eligible_customers(campaign), 25).get_page(
            request.GET.get("page")
        )
    return render(request, "customers/campaign_detail.html", context)


@login_required
@tenant_permission_required("customers.manage")
@require_POST
def campaign_test(request, campaign_id):
    campaign = get_object_or_404(EmailCampaign, tenant=request.tenant, pk=campaign_id)
    if request.user.email and transmit(
        f"[Test] {campaign.subject}",
        f"{campaign.body}\n\nUnsubscribe link will appear in customer emails.",
        request.user.email,
    ):
        messages.success(request, "Test email sent to your account address.")
    else:
        messages.error(request, "The test email could not be sent.")
    return redirect("customers:campaign_detail", campaign_id=campaign.pk)


@login_required
@tenant_permission_required("customers.manage")
@require_POST
def campaign_send(request, campaign_id):
    with transaction.atomic():
        require_financial_permission(
            tenant=request.tenant, actor=request.user, permission="customers.manage"
        )
        campaign = get_object_or_404(
            EmailCampaign.objects.select_for_update(),
            tenant=request.tenant,
            pk=campaign_id,
        )
        if not campaign.started_at:
            if not queue_campaign(request, campaign):
                messages.info(
                    request, "No customers currently have email marketing consent."
                )
                return redirect("customers:campaign_detail", campaign_id=campaign.pk)
    deadline = monotonic() + 8
    for _ in range(10):
        delivery = claim_delivery(campaign)
        if delivery is None:
            break
        deliver_campaign(request, campaign, delivery)
        if monotonic() >= deadline:
            break
    return redirect("customers:campaign_detail", campaign_id=campaign.pk)


def queue_campaign(request, campaign):
    recipients = eligible_customers(campaign).iterator()
    today = today_for(campaign.tenant)
    batch = []
    for customer in recipients:
        batch.append(
            Delivery(
                customer=customer,
                kind=Delivery.Kind.CAMPAIGN,
                document_id=campaign.pk,
                subject=campaign.subject,
                destination=customer.email,
                business_date=today,
                requested_by=request.user,
                status=Delivery.Status.QUEUED,
            )
        )
        if len(batch) == 500:
            Delivery.objects.bulk_create(batch)
            batch.clear()
    Delivery.objects.bulk_create(batch)
    if not campaign_deliveries(campaign).exists():
        return False
    campaign.started_at = timezone.now()
    campaign.save(update_fields=["started_at"])
    return True


@transaction.atomic
def claim_delivery(campaign):
    delivery = (
        campaign_deliveries(campaign)
        .select_for_update(of=("self",), skip_locked=True)
        .filter(status=Delivery.Status.QUEUED)
        .order_by("pk")
        .first()
    )
    if delivery:
        delivery.status = Delivery.Status.PENDING
        delivery.save(update_fields=["status"])
    return delivery


@transaction.atomic
def deliver_campaign(request, campaign, delivery):
    customer = Customer.objects.select_for_update().get(
        pk=delivery.customer_id, tenant=campaign.tenant
    )
    latest = (
        customer.communication_consents.filter(**MARKETING_EMAIL)
        .order_by("-pk")
        .first()
    )
    if (
        customer.status != Customer.Status.ACTIVE
        or not latest
        or not latest.allows(customer)
        or latest.destination != delivery.destination
    ):
        status = Delivery.Status.SKIPPED
    else:
        token = signing.dumps(delivery.pk, salt=UNSUBSCRIBE_SALT)
        unsubscribe_url = request.build_absolute_uri(
            reverse("customers:campaign_unsubscribe", args=[token])
        )
        body = (
            f"{campaign.body}\n\nUnsubscribe from marketing emails: {unsubscribe_url}"
        )
        status = (
            Delivery.Status.SENT
            if transmit(campaign.subject, body, delivery.destination)
            else Delivery.Status.FAILED
        )
    delivery.status = status
    delivery.save(update_fields=["status"])


@never_cache
@require_http_methods(["GET", "POST"])
def unsubscribe(request, token):
    try:
        delivery_id = signing.loads(token, salt=UNSUBSCRIBE_SALT)
    except signing.BadSignature as error:
        raise Http404 from error
    delivery = get_object_or_404(
        Delivery,
        pk=delivery_id,
        kind=Delivery.Kind.CAMPAIGN,
        status__in=[
            Delivery.Status.PENDING,
            Delivery.Status.SENT,
            Delivery.Status.FAILED,
        ],
    )
    if request.method == "POST":
        with transaction.atomic():
            customer = Customer.objects.select_for_update().get(pk=delivery.customer_id)
            if customer.email.strip() == delivery.destination:
                latest = (
                    customer.communication_consents.filter(**MARKETING_EMAIL)
                    .order_by("-pk")
                    .first()
                )
                if latest and latest.allows(customer):
                    consent = CommunicationConsent.objects.create(
                        customer=customer,
                        decision=CommunicationConsent.Decision.WITHDRAWN,
                        destination=delivery.destination,
                        source="Email unsubscribe link",
                        **MARKETING_EMAIL,
                    )
                    record_event(
                        tenant=customer.tenant,
                        actor=None,
                        action="customer.communication_consent_recorded",
                        entity_type="customer",
                        entity_id=customer.pk,
                        metadata={
                            "consent_id": consent.pk,
                            **MARKETING_EMAIL,
                            "decision": consent.decision,
                        },
                    )
    response = render(
        request, "customers/unsubscribe.html", {"confirmed": request.method == "POST"}
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
