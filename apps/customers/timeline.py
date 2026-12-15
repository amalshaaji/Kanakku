"""Customer activity ordered by business date."""

from zoneinfo import ZoneInfo

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Sum, UUIDField, Value
from django.db.models.functions import TruncDate
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit.services import record_event
from apps.customers.models import Customer, CustomerNote
from apps.customers.permissions import tenant_permission_required
from apps.payments.models import Payment, PaymentReversal
from apps.sales.forms import StyledForm
from apps.sales.models import Invoice
from apps.sales.selectors import MONEY, with_balances
from apps.sales.services import require_financial_permission, today_for
from apps.tenants.permissions import membership_has_permission


class FollowUpForm(StyledForm):
    body = forms.CharField(
        label="Follow-up note", max_length=1000, widget=forms.Textarea
    )

    due_on = forms.DateField(
        label="Due date", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    assigned_to = forms.ModelChoiceField(
        label="Assign to", queryset=get_user_model().objects.none(), required=False
    )

    def __init__(self, *args, tenant, **kwargs):
        self.tenant = tenant
        super().__init__(*args, **kwargs)
        self.fields["assigned_to"].queryset = (
            get_user_model()
            .objects.filter(is_active=True, pk__in=active_assignee_ids(tenant))
            .order_by("email")
        )

    def clean(self):
        data = super().clean()
        if data.get("assigned_to") and not data.get("due_on"):
            self.add_error("due_on", "Set a due date for an assigned follow-up.")
        return data


def active_assignee_ids(tenant):
    from apps.tenants.models import TenantMembership

    return TenantMembership.objects.filter(
        tenant=tenant,
        status=TenantMembership.Status.ACTIVE,
        role__in=["owner", "admin", "manager", "staff"],
    ).values("user_id")


def events_for(customer, documents):
    scope = {"tenant_id": customer.tenant_id, "invoice__customer": customer}

    def rows(query, day, kind, link, amount, description):
        return query.order_by().values(
            event_day=day,
            event_kind=kind,
            source_id=link,
            event_amount=amount,
            detail=description,
            sort_id=F("pk"),
            event_time=F("created_at"),
        )

    invoices = rows(
        documents,
        F("issue_date"),
        F("kind"),
        F("pk"),
        F("total"),
        F("number"),
    )
    receipts = rows(
        Payment.objects.filter(**scope),
        F("date"),
        Value("payment"),
        F("invoice_id"),
        F("amount"),
        F("invoice__number"),
    )
    reversals = rows(
        PaymentReversal.objects.filter(**scope),
        F("date"),
        Value("reversal"),
        F("invoice_id"),
        F("payment__amount"),
        F("invoice__number"),
    )
    notes = rows(
        customer.notes.all(),
        TruncDate("created_at", tzinfo=ZoneInfo(customer.tenant.timezone)),
        Value("note"),
        Value(None, output_field=UUIDField()),
        Value(None, output_field=MONEY),
        F("body"),
    )
    quotes = rows(
        customer.quotes.all(),
        TruncDate("created_at", tzinfo=ZoneInfo(customer.tenant.timezone)),
        Value("quote"),
        F("pk"),
        Value(None, output_field=MONEY),
        F("title"),
    )
    return invoices.union(receipts, reversals, notes, quotes, all=True).order_by(
        "-event_day", "-event_time", "event_kind", "-sort_id"
    )


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("customers.view")
def customer_timeline(request, customer_id):
    tenant = request.tenant
    customer = get_object_or_404(Customer, tenant=tenant, pk=customer_id)
    can_note = membership_has_permission(request.tenant_membership, "customers.manage")
    form = FollowUpForm(
        request.POST if request.method == "POST" else None, tenant=tenant
    )
    if request.method == "POST":
        if not can_note:
            raise PermissionDenied
        with transaction.atomic():
            require_financial_permission(
                tenant=tenant, actor=request.user, permission="customers.manage"
            )
            if form.is_valid():
                note = CustomerNote.objects.create(
                    customer=customer, created_by=request.user, **form.cleaned_data
                )
                record_event(
                    tenant=tenant,
                    actor=request.user,
                    action="customer.follow_up_recorded",
                    entity_type="customer_note",
                    entity_id=note.pk,
                )
                return redirect("customers:timeline", customer_id=customer.pk)

    documents = Invoice.objects.filter(tenant=tenant, customer=customer, state="issued")
    outstanding = with_balances(documents.filter(kind=Invoice.Kind.INVOICE)).aggregate(
        total=Sum("outstanding_amount", default=0)
    )["total"]
    events = Paginator(events_for(customer, documents), 25).get_page(
        request.GET.get("page")
    )
    events.object_list = list(events.object_list)
    notes = customer.notes.in_bulk(
        [event["sort_id"] for event in events if event["event_kind"] == "note"]
    )
    for event in events:
        event["note"] = (
            notes.get(event["sort_id"]) if event["event_kind"] == "note" else None
        )
    return render(
        request,
        "customers/timeline.html",
        {
            "customer": customer,
            "outstanding": outstanding,
            "page_obj": events,
            "whatsapp_page": Paginator(
                customer.whatsapp_deliveries.select_related("requested_by").order_by(
                    "-requested_at", "pk"
                ),
                15,
            ).get_page(request.GET.get("whatsapp_page")),
            "delivery_page": Paginator(
                customer.email_deliveries.select_related("requested_by").order_by(
                    "-pk"
                ),
                15,
            ).get_page(request.GET.get("delivery_page")),
            "form": form,
            "can_note": can_note,
            "follow_ups": customer.notes.filter(
                due_on__isnull=False, completed_at__isnull=True
            )
            .select_related("assigned_to")
            .order_by("due_on", "pk")[:25],
        },
    )


@login_required
@require_GET
@tenant_permission_required("customers.view")
def due_follow_ups(request):
    today = today_for(request.tenant)
    scheduled = (
        CustomerNote.objects.filter(
            customer__tenant=request.tenant,
            due_on__lte=today,
            completed_at__isnull=True,
        )
        .select_related("customer", "assigned_to")
        .order_by("due_on", "pk")
    )
    return render(
        request,
        "customers/follow_ups.html",
        {
            "page_obj": Paginator(scheduled, 25).get_page(request.GET.get("page")),
            "today": today,
            "can_note": membership_has_permission(
                request.tenant_membership, "customers.manage"
            ),
        },
    )


@login_required
@require_POST
@tenant_permission_required("customers.manage")
@transaction.atomic
def complete_follow_up(request, note_id):
    tenant = require_financial_permission(
        tenant=request.tenant, actor=request.user, permission="customers.manage"
    )
    note = get_object_or_404(
        CustomerNote.objects.select_for_update(),
        pk=note_id,
        customer__tenant=tenant,
        due_on__isnull=False,
    )
    if note.completed_at is None:
        note.completed_at = timezone.now()
        note.save(update_fields=["completed_at"])
        record_event(
            tenant=tenant,
            actor=request.user,
            action="customer.follow_up_completed",
            entity_type="customer_note",
            entity_id=note.pk,
        )
    return redirect("customers:timeline", customer_id=note.customer_id)
