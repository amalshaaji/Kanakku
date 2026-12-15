from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit.services import record_event
from apps.customers.models import Customer, CustomerQuote, SalesLead
from apps.customers.permissions import tenant_permission_required
from apps.customers.timeline import active_assignee_ids
from apps.sales.forms import StyledForm
from apps.sales.services import require_financial_permission, today_for
from apps.tenants.permissions import membership_has_permission

Stage = SalesLead.Stage
NEXT_STAGES = {
    Stage.NEW: (Stage.QUALIFIED, Stage.LOST),
    Stage.QUALIFIED: (Stage.QUOTED, Stage.LOST),
    Stage.QUOTED: (Stage.WON, Stage.LOST),
}


class LeadForm(StyledForm):
    name = forms.CharField(label="Lead or opportunity name", max_length=200)
    email = forms.EmailField(label="Contact email", required=False)
    notes = forms.CharField(max_length=2000, required=False, widget=forms.Textarea)
    assigned_to = forms.ModelChoiceField(
        queryset=get_user_model().objects.none(), required=False
    )
    follow_up_on = forms.DateField(
        label="Follow-up date",
        required=False,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    stage = forms.ChoiceField()
    customer = forms.ModelChoiceField(queryset=Customer.objects.none(), required=False)

    def __init__(self, *args, tenant, lead, **kwargs):
        fields = ("name", "email", "notes", "assigned_to", "follow_up_on", "stage")
        initial = {field: getattr(lead, field) for field in fields}
        initial["assigned_to"] = lead.assigned_to_id
        initial["customer"] = lead.customer_id
        super().__init__(*args, initial=initial, **kwargs)
        self.fields["assigned_to"].queryset = (
            get_user_model()
            .objects.filter(is_active=True, pk__in=active_assignee_ids(tenant))
            .order_by("email")
        )
        self.fields["customer"].queryset = (
            Customer.objects.filter(tenant=tenant)
            .filter(Q(status=Customer.Status.ACTIVE) | Q(pk=lead.customer_id))
            .order_by("name", "pk")
        )
        if lead.quote_id:
            self.fields["customer"].disabled = True
            self.fields[
                "customer"
            ].help_text = "This customer belongs to the linked quote."
        if lead._state.adding:
            self.fields.pop("stage")
        else:
            current = Stage(lead.stage)
            stages = (current, *NEXT_STAGES.get(current, ()))
            self.fields["stage"].choices = [
                (stage.value, stage.label) for stage in stages
            ]


class DealQuoteChoice(forms.ModelChoiceField):
    def label_from_instance(self, quote):
        return (
            f"{quote.title} ({quote.get_status_display()}, "
            f"{quote.currency} {quote.total})"
        )


class DealQuoteForm(StyledForm):
    quote = DealQuoteChoice(queryset=CustomerQuote.objects.none())

    def __init__(self, *args, lead, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["quote"].queryset = CustomerQuote.objects.filter(
            customer_id=lead.customer_id,
            customer__tenant_id=lead.tenant_id,
            deal__isnull=True,
        ).order_by("-created_at")


@login_required
@tenant_permission_required("customers.view")
@require_GET
def pipeline(request):
    leads = SalesLead.objects.filter(tenant=request.tenant)
    counts = {
        row["stage"]: row["total"]
        for row in leads.values("stage").annotate(total=Count("pk"))
    }
    selected_stage = request.GET.get("stage", "")
    if selected_stage in Stage.values:
        leads = leads.filter(stage=selected_stage)
    return render(
        request,
        "customers/pipeline.html",
        {
            "stages": [(stage, counts.get(stage, 0)) for stage in Stage],
            "selected_stage": selected_stage,
            "page_obj": Paginator(
                leads.select_related("assigned_to").order_by("-updated_at", "pk"), 25
            ).get_page(request.GET.get("page")),
            "today": today_for(request.tenant),
            "can_manage": membership_has_permission(
                request.tenant_membership, "customers.manage"
            ),
        },
    )


@login_required
@tenant_permission_required("customers.manage")
@require_http_methods(["GET", "POST"])
def lead_edit(request, lead_id=None):
    leads = SalesLead.objects.filter(tenant=request.tenant)
    if request.method == "POST":
        with transaction.atomic():
            require_financial_permission(
                tenant=request.tenant, actor=request.user, permission="customers.manage"
            )
            lead = (
                get_object_or_404(leads.select_for_update(), pk=lead_id)
                if lead_id
                else SalesLead(tenant=request.tenant)
            )
            form = LeadForm(request.POST, tenant=request.tenant, lead=lead)
            if form.is_valid():
                previous_stage = lead.stage if lead_id else None
                for field, value in form.cleaned_data.items():
                    setattr(lead, field, value)
                lead.save()
                record_event(
                    tenant=request.tenant,
                    actor=request.user,
                    action="customer.lead_updated"
                    if lead_id
                    else "customer.lead_created",
                    entity_type="sales_lead",
                    entity_id=lead.pk,
                    metadata={"previous_stage": previous_stage, "stage": lead.stage},
                )
                messages.success(request, "Lead saved.")
                return redirect("customers:pipeline")
    else:
        lead = get_object_or_404(leads, pk=lead_id) if lead_id else SalesLead()
        form = LeadForm(tenant=request.tenant, lead=lead)
    return render(
        request,
        "customers/lead_form.html",
        {
            "form": form,
            "lead": lead if lead_id else None,
            "quote_form": DealQuoteForm(lead=lead)
            if lead.customer_id and not lead.quote_id
            else None,
            "can_view_invoice": membership_has_permission(
                request.tenant_membership, "invoices.view"
            ),
        },
    )


@login_required
@tenant_permission_required("customers.manage")
@require_POST
@transaction.atomic
def link_quote(request, lead_id):
    require_financial_permission(
        tenant=request.tenant, actor=request.user, permission="customers.manage"
    )
    lead = get_object_or_404(
        SalesLead.objects.select_for_update(), pk=lead_id, tenant=request.tenant
    )
    if not lead.customer_id or lead.quote_id:
        messages.error(
            request, "Select a customer first. Each deal can have one quote."
        )
    else:
        form = DealQuoteForm(request.POST, lead=lead)
        if form.is_valid():
            link_deal_quote(lead, form.cleaned_data["quote"], request.user)
            messages.success(request, "Quote linked.")
        else:
            messages.error(request, "Choose an available quote for this customer.")
    return redirect("customers:lead_edit", lead_id=lead.pk)


def link_deal_quote(lead, quote, actor):
    lead.quote = quote
    lead.save(update_fields=["quote", "updated_at"])
    record_event(
        tenant=lead.tenant,
        actor=actor,
        action="customer.deal_quote_linked",
        entity_type="sales_lead",
        entity_id=lead.pk,
        metadata={"quote_id": str(quote.pk)},
    )
