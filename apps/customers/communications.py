from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from apps.audit.services import record_event
from apps.customers.models import CommunicationConsent, Customer
from apps.customers.permissions import tenant_permission_required
from apps.sales.forms import StyledForm
from apps.sales.services import require_financial_permission
from apps.tenants.permissions import membership_has_permission


class ConsentForm(StyledForm):
    channel = forms.ChoiceField(choices=CommunicationConsent.Channel.choices)
    purpose = forms.ChoiceField(choices=CommunicationConsent.Purpose.choices)
    decision = forms.ChoiceField(
        choices=[("", "Choose a decision"), *CommunicationConsent.Decision.choices]
    )
    source = forms.CharField(
        label="Consent source",
        max_length=200,
        help_text="Record how the customer gave or withdrew permission.",
    )


@login_required
@tenant_permission_required("customers.view")
@require_http_methods(["GET", "POST"])
def preferences(request, customer_id):
    customers = Customer.objects.filter(tenant=request.tenant)
    customer = get_object_or_404(customers, pk=customer_id)
    can_manage = membership_has_permission(
        request.tenant_membership, "customers.manage"
    )
    form = ConsentForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        if not can_manage:
            raise PermissionDenied
        if form.is_valid():
            with transaction.atomic():
                require_financial_permission(
                    tenant=request.tenant,
                    actor=request.user,
                    permission="customers.manage",
                )
                customer = get_object_or_404(
                    customers.select_for_update(), pk=customer_id
                )
                data = form.cleaned_data
                destination = CommunicationConsent.destination_for(
                    customer, data["channel"]
                )
                if (
                    data["decision"] == CommunicationConsent.Decision.GRANTED
                    and not destination
                ):
                    form.add_error(
                        "channel",
                        "Add the customer's email or phone before recording opt-in.",
                    )
                else:
                    consent = CommunicationConsent.objects.create(
                        customer=customer,
                        destination=destination,
                        recorded_by=request.user,
                        **data,
                    )
                    record_event(
                        tenant=request.tenant,
                        actor=request.user,
                        action="customer.communication_consent_recorded",
                        entity_type="customer",
                        entity_id=customer.pk,
                        metadata={
                            "consent_id": consent.pk,
                            "channel": consent.channel,
                            "purpose": consent.purpose,
                            "decision": consent.decision,
                        },
                    )
                    messages.success(request, "Communication preference recorded.")
                    return redirect("customers:communications", customer_id=customer.pk)
    latest = {
        (entry.channel, entry.purpose): entry
        for entry in CommunicationConsent.latest_for(customer)
    }
    preferences = []
    for channel in CommunicationConsent.Channel:
        for purpose in CommunicationConsent.Purpose:
            entry = latest.get((channel, purpose))
            status = "No consent recorded"
            if entry:
                if entry.decision == CommunicationConsent.Decision.WITHDRAWN:
                    status = "Opted out"
                else:
                    status = "Opted in" if entry.allows(customer) else "Contact changed"
            preferences.append((channel.label, purpose.label, status))
    return render(
        request,
        "customers/communications.html",
        {
            "customer": customer,
            "can_manage": can_manage,
            "form": form,
            "preferences": preferences,
            "page_obj": Paginator(
                customer.communication_consents.select_related("recorded_by").order_by(
                    "-pk"
                ),
                20,
            ).get_page(request.GET.get("page")),
        },
    )
