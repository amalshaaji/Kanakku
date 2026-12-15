"""Customer proposals and their recorded decisions."""

from decimal import ROUND_HALF_UP, Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit.services import record_event
from apps.customers.models import Customer, CustomerQuote, CustomerQuoteLine, SalesLead
from apps.customers.permissions import tenant_permission_required
from apps.sales.forms import StyledForm
from apps.sales.services import require_financial_permission, today_for
from apps.tenants.permissions import membership_has_permission


class QuoteForm(StyledForm, forms.ModelForm):
    total = forms.DecimalField(
        label="Quoted total",
        max_digits=18,
        decimal_places=2,
        min_value=0,
        required=False,
        help_text="Enter a total for a quote without line items.",
    )

    class Meta:
        model = CustomerQuote
        fields = ["title", "scope", "total", "valid_until"]
        labels = {"scope": "Products, services and terms", "total": "Quoted total"}
        widgets = {"valid_until": forms.DateInput(attrs={"type": "date"})}


class QuoteLineForm(StyledForm):
    description = forms.CharField(max_length=200)
    quantity = forms.DecimalField(
        max_digits=10, decimal_places=4, min_value=Decimal("0.0001")
    )
    unit_price = forms.DecimalField(
        label="Unit price", max_digits=14, decimal_places=4, min_value=0
    )


QuoteLines = forms.formset_factory(
    QuoteLineForm, extra=5, max_num=25, validate_max=True, absolute_max=25
)


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("customers.manage")
def quote_create(request, customer_id=None, lead_id=None):
    from apps.customers.pipeline import link_deal_quote

    tenant = request.tenant
    lead = None
    if lead_id:
        lead = get_object_or_404(
            SalesLead, pk=lead_id, tenant=tenant, customer__isnull=False
        )
        if lead.quote_id:
            return redirect("customers:quote_detail", quote_id=lead.quote_id)
        customer_id = lead.customer_id
    customer = get_object_or_404(
        Customer, tenant=tenant, pk=customer_id, status="active"
    )
    form = QuoteForm(request.POST if request.method == "POST" else None)
    line_data = request.POST if request.method == "POST" else None
    # Preserve the single-total workflow for submissions from the earlier form.
    if line_data is not None and "lines-TOTAL_FORMS" not in line_data:
        if not any(key.startswith("lines-") for key in line_data):
            line_data = {"lines-TOTAL_FORMS": "0", "lines-INITIAL_FORMS": "0"}
    lines = QuoteLines(line_data, prefix="lines")
    if form.is_valid() and lines.is_valid():
        entries = [
            CustomerQuoteLine(
                **line.cleaned_data,
                total=(
                    line.cleaned_data["quantity"] * line.cleaned_data["unit_price"]
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            )
            for line in lines
            if line.has_changed()
        ]
        total = (
            sum(entry.total for entry in entries)
            if entries
            else form.cleaned_data["total"]
        )
        if total is None:
            form.add_error("total", "Enter a quoted total or add line items.")
        elif total > Decimal("9999999999999999.99"):
            form.add_error(None, "The quote total is too large.")
        elif form.cleaned_data["valid_until"] < today_for(tenant):
            form.add_error("valid_until", "Choose today or a future date.")
        else:
            with transaction.atomic():
                require_financial_permission(
                    tenant=tenant, actor=request.user, permission="customers.manage"
                )
                if lead:
                    lead = get_object_or_404(
                        SalesLead.objects.select_for_update(),
                        pk=lead.pk,
                        tenant=tenant,
                        customer_id=customer_id,
                    )
                    if lead.quote_id:
                        return redirect(
                            "customers:quote_detail", quote_id=lead.quote_id
                        )
                customer = get_object_or_404(
                    Customer, tenant=tenant, pk=customer_id, status="active"
                )
                quote = form.save(commit=False)
                quote.customer = customer
                quote.currency = tenant.currency
                quote.created_by = request.user
                quote.total = total
                quote.save()
                if lead:
                    link_deal_quote(lead, quote, request.user)
                for entry in entries:
                    entry.quote = quote
                CustomerQuoteLine.objects.bulk_create(entries)
                record_event(
                    tenant=tenant,
                    actor=request.user,
                    action="customer.quote_created",
                    entity_type="customer_quote",
                    entity_id=quote.pk,
                )
            return redirect("customers:quote_detail", quote_id=quote.pk)
    return render(
        request,
        "customers/quote_form.html",
        {"customer": customer, "form": form, "lines": lines, "lead": lead},
    )


@login_required
@require_GET
@tenant_permission_required("customers.view")
def quote_detail(request, quote_id):
    quote = get_object_or_404(
        CustomerQuote.objects.select_related("customer"),
        customer__tenant=request.tenant,
        pk=quote_id,
    )
    return render(
        request,
        "customers/quote_detail.html",
        {
            "quote": quote,
            "can_convert": quote.customer.status == Customer.Status.ACTIVE
            and membership_has_permission(request.tenant_membership, "invoices.manage"),
            "expired": quote.status == CustomerQuote.Status.OPEN
            and quote.valid_until < today_for(request.tenant),
            "can_manage": membership_has_permission(
                request.tenant_membership, "customers.manage"
            ),
        },
    )


@login_required
@require_POST
@tenant_permission_required("customers.manage")
@transaction.atomic
def quote_decision(request, quote_id):
    decision = request.POST.get("status")
    if decision not in {CustomerQuote.Status.ACCEPTED, CustomerQuote.Status.DECLINED}:
        return HttpResponseBadRequest("Choose an accepted or declined decision.")
    tenant = require_financial_permission(
        tenant=request.tenant, actor=request.user, permission="customers.manage"
    )
    quote = get_object_or_404(CustomerQuote, customer__tenant=tenant, pk=quote_id)
    if quote.status == decision:
        return redirect("customers:quote_detail", quote_id=quote.pk)
    if quote.status != CustomerQuote.Status.OPEN or quote.valid_until < today_for(
        tenant
    ):
        messages.error(request, "This quote is closed or expired.")
    else:
        quote.status = decision
        quote.save(update_fields=["status"])
        record_event(
            tenant=tenant,
            actor=request.user,
            action=f"customer.quote_{decision}",
            entity_type="customer_quote",
            entity_id=quote.pk,
        )
    return redirect("customers:quote_detail", quote_id=quote.pk)
