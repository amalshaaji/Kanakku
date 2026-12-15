import uuid
from decimal import ROUND_HALF_UP, Decimal, localcontext

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from apps.audit.services import record_event
from apps.catalog.models import CatalogItem
from apps.catalog.permissions import tenant_permission_required
from apps.customers.models import CustomerQuote
from apps.inventory.dispatches import invoice_dispatch_lines
from apps.inventory.models import StockMovement
from apps.live.models import RecordPresence
from apps.payments.forms import PaymentForm
from apps.sales.forms import (
    ExchangeDifferenceForm,
    ExchangeSettlementForm,
    InvoiceForm,
    IssueForm,
    LineFormSet,
    SellerProfileForm,
)
from apps.sales.models import ExchangeSettlement, Invoice, InvoiceLine, SellerProfile
from apps.sales.selectors import with_balances
from apps.sales.services import (
    issue_invoice,
    require_financial_permission,
    save_draft,
    save_seller_profile,
    today_for,
)
from apps.tenants.permissions import membership_has_permission


def tenant_documents(request):
    return Invoice.objects.filter(tenant=request.tenant).select_related(
        "customer", "parent", "tenant"
    )


@login_required
@tenant_permission_required("invoices.view")
def invoice_list(request):
    documents = with_balances(tenant_documents(request))
    search = request.GET.get("q", "").strip()[:100]
    state = request.GET.get("state", "all")
    if state in Invoice.State.values:
        documents = documents.filter(state=state)
    if search:
        documents = documents.filter(
            Q(number__icontains=search)
            | Q(customer__name__icontains=search)
            | Q(buyer_snapshot__name__icontains=search)
        )
    return render(
        request,
        "sales/invoice_list.html",
        {
            "page_obj": Paginator(documents, 25).get_page(request.GET.get("page")),
            "search": search,
            "state_filter": state,
            "can_manage": membership_has_permission(
                request.tenant_membership, "invoices.manage"
            ),
            "can_settings": membership_has_permission(
                request.tenant_membership, "business.manage"
            ),
        },
    )


@login_required
@tenant_permission_required("invoices.view")
def invoice_detail(request, invoice_id):
    invoice = get_object_or_404(
        with_balances(tenant_documents(request)).prefetch_related("lines"),
        pk=invoice_id,
    )
    stock_lines = (
        invoice_dispatch_lines(invoice)
        if invoice.state == "issued" and invoice.kind == "invoice"
        else []
    )
    return render(
        request,
        "sales/invoice_detail.html",
        {
            "invoice": invoice,
            "financials": invoice.financials,
            "dispatch_lines": stock_lines,
            "has_dispatch_remaining": any(
                row.remaining_quantity > 0 for row in stock_lines
            ),
            "can_dispatch": membership_has_permission(
                request.tenant_membership, "inventory.manage"
            ),
            "dispatches": invoice.dispatches.filter(
                tenant=request.tenant
            ).select_related("warehouse", "reversal")[:5],
            "issue_form": IssueForm(initial={"revision": invoice.revision}),
            "payment_form": PaymentForm(
                initial={
                    "date": today_for(request.tenant),
                    "amount": invoice.outstanding_amount,
                }
            ),
            "payments": invoice.payments.filter(tenant=request.tenant).select_related(
                "reversal", "created_by"
            ),
            "corrections": invoice.corrections.filter(tenant=request.tenant).order_by(
                "created_at"
            ),
            "can_manage": membership_has_permission(
                request.tenant_membership,
                "invoices.manage" if invoice.kind == "invoice" else "invoices.correct",
            ),
            "can_issue": membership_has_permission(
                request.tenant_membership, "invoices.issue"
            )
            and (
                invoice.kind == "invoice"
                or membership_has_permission(
                    request.tenant_membership, "invoices.correct"
                )
            ),
            "can_record": membership_has_permission(
                request.tenant_membership, "payments.record"
            ),
            "can_reverse": membership_has_permission(
                request.tenant_membership, "payments.reverse"
            ),
            "can_correct": membership_has_permission(
                request.tenant_membership, "invoices.correct"
            ),
            "share_url": request.build_absolute_uri(
                reverse("live:public_invoice", kwargs={"token": invoice.public_token})
            )
            if invoice.public_token
            else "",
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
@tenant_permission_required("invoices.manage")
def exchange_review(request, invoice_id):
    invoice = get_object_or_404(
        with_balances(tenant_documents(request)),
        pk=invoice_id,
        state="issued",
        kind="invoice",
    )
    if not invoice_dispatch_lines(invoice):
        raise Http404
    recording = request.method == "POST"
    if recording:
        require_financial_permission(
            tenant=request.tenant, actor=request.user, permission="invoices.correct"
        )
    difference_form = ExchangeDifferenceForm(
        request.POST if recording else request.GET or None, invoice=invoice
    )
    settlement_form = (
        ExchangeSettlementForm(request.POST, invoice=invoice) if recording else None
    )
    membership = request.tenant_membership
    estimate = None
    if difference_form.is_valid():
        dispatch = difference_form.cleaned_data["dispatch"]
        replacement = difference_form.cleaned_data["replacement"]
        returned_lines = (
            StockMovement.objects.filter(
                tenant=request.tenant,
                dispatch_line__dispatch=dispatch,
                kind=StockMovement.Kind.DISPATCH_REVERSE,
            )
            .values(
                "dispatch_line__invoice_line__total",
                "dispatch_line__invoice_line__quantity",
                "dispatch_line__invoice_line_id",
            )
            .annotate(returned_quantity=Sum("quantity"))
        )
        with localcontext() as context:
            context.prec = 60
            returned_total = sum(
                (
                    row["dispatch_line__invoice_line__total"]
                    * row["returned_quantity"]
                    / row["dispatch_line__invoice_line__quantity"]
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                for row in returned_lines
            )
        difference = replacement.total - returned_total
        estimate = {
            "returned_total": returned_total,
            "replacement": replacement,
            "amount": abs(difference),
            "direction": "collect"
            if difference > 0
            else "refund"
            if difference < 0
            else "even",
        }
        permission = (
            "payments.record"
            if difference > 0
            else "payments.reverse"
            if difference < 0
            else "invoices.correct"
        )
        can_settle = membership_has_permission(membership, "invoices.correct") and (
            membership_has_permission(membership, permission)
        )
        already_recorded = ExchangeSettlement.objects.filter(
            Q(dispatch=dispatch) | Q(replacement=replacement)
        ).exists()
        if recording:
            if not can_settle:
                raise PermissionDenied
            require_financial_permission(
                tenant=request.tenant, actor=request.user, permission=permission
            )
            if settlement_form.is_valid():
                if already_recorded:
                    settlement_form.add_error(
                        None, "This dispatch or replacement already has a settlement."
                    )
                elif settlement_form.cleaned_data["expected_difference"] != difference:
                    settlement_form.add_error(
                        None, "The difference changed. Recalculate before recording it."
                    )
                else:
                    settlement = ExchangeSettlement.objects.create(
                        dispatch=dispatch,
                        replacement=replacement,
                        returned_value=returned_total,
                        difference=difference,
                        reference=settlement_form.cleaned_data["reference"],
                        recorded_by=request.user,
                    )
                    record_event(
                        tenant=request.tenant,
                        actor=request.user,
                        action="sales.exchange_settlement_recorded",
                        entity_type="exchange_settlement",
                        entity_id=settlement.pk,
                        correlation_id=request.request_id,
                    )
                    messages.success(request, "Exchange settlement recorded.")
                    return redirect("sales:exchange_review", invoice_id=invoice.pk)
        elif can_settle and not already_recorded:
            settlement_form = ExchangeSettlementForm(
                invoice=invoice,
                initial={
                    "dispatch": dispatch.pk,
                    "replacement": replacement.pk,
                    "expected_difference": difference,
                },
            )
    return render(
        request,
        "sales/exchange_review.html",
        {
            "invoice": invoice,
            "difference_form": difference_form,
            "estimate": estimate,
            "settlement_form": settlement_form,
            "settlements": ExchangeSettlement.objects.filter(
                dispatch__invoice=invoice, dispatch__tenant=request.tenant
            )
            .select_related("replacement", "recorded_by")
            .order_by("-recorded_at"),
            "can_credit": membership_has_permission(membership, "invoices.correct"),
            "dispatches": invoice.dispatches.filter(
                tenant=request.tenant
            ).select_related("warehouse"),
        },
    )


@login_required
@require_POST
@tenant_permission_required("invoices.view")
def share_invoice(request, invoice_id):
    invoice = get_object_or_404(
        tenant_documents(request),
        pk=invoice_id,
        state=Invoice.State.ISSUED,
        kind=Invoice.Kind.INVOICE,
    )
    if not invoice.public_token:
        invoice.public_token = uuid.uuid4()
        invoice.save(update_fields=["public_token"])
    messages.success(request, "A secure customer link is ready to copy and share.")
    return redirect("sales:detail", invoice_id=invoice.pk)


@login_required
@tenant_permission_required("invoices.manage")
def invoice_edit(request, invoice_id=None):
    invoice = (
        get_object_or_404(tenant_documents(request), pk=invoice_id)
        if invoice_id
        else None
    )
    if invoice and not invoice.is_draft:
        messages.error(
            request, "Issued documents cannot be edited. Use a linked correction note."
        )
        return redirect("sales:detail", invoice_id=invoice.pk)
    other_editors = []
    if invoice:
        other_editors = list(
            RecordPresence.objects.filter(
                tenant=request.tenant,
                object_type="invoice",
                object_id=str(invoice.pk),
                editing=True,
                updated_at__gte=RecordPresence.active_since(),
            )
            .exclude(user=request.user)
            .values_list("user__full_name", "user__email")[:5]
        )
    kind = invoice.kind if invoice else request.GET.get("kind", "invoice")
    parent = invoice.parent if invoice else None
    if kind != "invoice":
        if kind not in {"credit_note", "debit_note"} or not membership_has_permission(
            request.tenant_membership, "invoices.correct"
        ):
            raise PermissionDenied
    if not invoice and kind != "invoice":
        try:
            parent_id = uuid.UUID(str(request.GET.get("parent")))
        except (ValueError, TypeError) as error:
            raise Http404 from error
        parent = get_object_or_404(
            tenant_documents(request),
            pk=parent_id,
            state="issued",
            kind="invoice",
        )
    initial = {
        "issue_date": today_for(request.tenant),
        "due_date": today_for(request.tenant),
    }
    replacement_source = None
    if not invoice and kind == "invoice" and request.GET.get("replacement_for"):
        try:
            source_id = uuid.UUID(request.GET["replacement_for"])
        except ValueError as error:
            raise Http404 from error
        replacement_source = get_object_or_404(
            tenant_documents(request), pk=source_id, state="issued", kind="invoice"
        )
        if not invoice_dispatch_lines(replacement_source):
            raise Http404
    quote = None
    if not invoice and kind == "invoice" and request.GET.get("quote"):
        if replacement_source:
            raise Http404
        try:
            quote_id = uuid.UUID(request.GET["quote"])
        except ValueError as error:
            raise Http404 from error
        quote = get_object_or_404(
            CustomerQuote.objects.select_related("customer"),
            pk=quote_id,
            customer__tenant=request.tenant,
            customer__status="active",
            status=CustomerQuote.Status.ACCEPTED,
        )
        if quote.converted_invoice_id:
            return redirect("sales:detail", invoice_id=quote.converted_invoice_id)
        initial.update(
            customer=quote.customer_id,
            delivery_address=quote.customer.billing_address,
            notes=f"Accepted quote: {quote.title}.",
        )
    basis = invoice or parent or replacement_source
    if basis:
        initial.update(
            {
                field: getattr(basis, field)
                for field in (
                    "issue_date",
                    "due_date",
                    "buyer_gstin",
                    "buyer_state",
                    "place_of_supply",
                    "supply_type",
                    "delivery_address",
                    "notes",
                    "reason",
                )
            }
        )
        initial["customer"] = basis.customer_id
        if not invoice:
            initial.update(
                issue_date=today_for(request.tenant),
                due_date=today_for(request.tenant),
                reason="",
            )
    if replacement_source:
        initial["notes"] = f"Replacement for invoice {replacement_source.number}."
    if invoice:
        initial.update(revision=invoice.revision)
    form = InvoiceForm(
        request.POST or None, tenant=request.tenant, parent=parent, initial=initial
    )
    line_initial = (
        [
            {
                "item": line.item_id,
                "source_line": line.source_line_id,
                "description": line.description,
                "quantity": line.quantity,
                "unit_price": line.unit_price,
                "discount": line.discount,
            }
            for line in invoice.lines.filter(tenant=request.tenant)
        ]
        if invoice
        else []
    )
    if quote:
        line_initial = [
            {"description": line.description, "quantity": line.quantity}
            for line in quote.lines.all()
        ] or [{"description": quote.title, "quantity": 1}]
    line_form_kwargs = {"tenant": request.tenant, "kind": kind, "parent": parent}
    if kind == "credit_note":
        creditable_lines = (
            InvoiceLine.objects.filter(tenant=request.tenant, invoice__state="issued")
            .filter(
                Q(invoice=parent)
                | Q(invoice__parent=parent, invoice__kind="debit_note")
            )
            .select_related("invoice")
        )
        line_form_kwargs["source_line_choices"] = [
            (
                line.pk,
                f"{line.invoice.number}: {line.description} "
                f"({line.quantity} {line.unit})",
            )
            for line in creditable_lines
        ]
    else:
        item_choices = (
            CatalogItem.objects.filter(
                tenant=request.tenant,
                active=True,
                price__isnull=False,
                tax_rate__isnull=False,
                tax_treatment__isnull=False,
            )
            .only("id", "name")
            .order_by("name")
        )
        line_form_kwargs["item_choices"] = [
            (item.pk, item.name) for item in item_choices
        ]
    line_forms = LineFormSet(
        request.POST or None,
        initial=line_initial,
        prefix="lines",
        form_kwargs=line_form_kwargs,
    )
    if request.method == "POST":
        header_valid = form.is_valid()
        lines_valid = line_forms.is_valid()
        if header_valid and lines_valid:
            try:
                with transaction.atomic():
                    if quote:
                        require_financial_permission(
                            tenant=request.tenant,
                            actor=request.user,
                            permission="invoices.manage",
                        )
                        quote = get_object_or_404(
                            CustomerQuote.objects.select_for_update(),
                            pk=quote.pk,
                            customer__tenant=request.tenant,
                            status=CustomerQuote.Status.ACCEPTED,
                            customer__status="active",
                        )
                        if quote.converted_invoice_id:
                            return redirect(
                                "sales:detail", invoice_id=quote.converted_invoice_id
                            )
                        if form.cleaned_data["customer"].pk != quote.customer_id:
                            raise ValidationError(
                                "Use the customer on the accepted quote."
                            )
                    key = form.cleaned_data["key"]
                    if quote:
                        key = uuid.uuid5(quote.pk, str(key))
                    saved = save_draft(
                        tenant=request.tenant,
                        actor=request.user,
                        invoice_id=invoice.pk if invoice else None,
                        revision=form.cleaned_data.get("revision"),
                        data=form.payload(kind=kind, parent=parent),
                        lines=[
                            line_form.payload()
                            for line_form in line_forms
                            if line_form.cleaned_data
                            and not line_form.cleaned_data.get("DELETE")
                        ],
                        key=key,
                        correlation_id=request.request_id,
                    )
                    if quote:
                        quote.converted_invoice = saved
                        quote.save(update_fields=["converted_invoice"])
                        record_event(
                            tenant=request.tenant,
                            actor=request.user,
                            action="customer.quote_converted",
                            entity_type="customer_quote",
                            entity_id=quote.pk,
                            metadata={"invoice_id": str(saved.pk)},
                        )
            except ValidationError as error:
                form.add_error(None, error.messages)
            else:
                messages.success(request, "Draft saved.")
                return redirect("sales:detail", invoice_id=saved.pk)
    return render(
        request,
        "sales/invoice_form.html",
        {
            "form": form,
            "line_forms": line_forms,
            "invoice": invoice,
            "kind": kind,
            "parent": parent,
            "source_quote": quote,
            "line_count": len(line_initial),
            "presence_record_type": "invoice",
            "presence_record_id": str(invoice.pk) if invoice else "",
            "other_editors": [
                name or email.split("@", 1)[0] for name, email in other_editors
            ],
        },
    )


@login_required
@require_POST
@tenant_permission_required("invoices.issue")
def issue(request, invoice_id):
    invoice = get_object_or_404(tenant_documents(request), pk=invoice_id)
    form = IssueForm(request.POST)
    if form.is_valid():
        try:
            issue_invoice(
                tenant=request.tenant,
                actor=request.user,
                invoice_id=invoice.pk,
                revision=form.cleaned_data["revision"],
                key=form.cleaned_data["key"],
                correlation_id=request.request_id,
            )
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, "Document issued. Its details are now immutable.")
    else:
        messages.error(request, "Invalid issue request. Reload the page and try again.")
    return redirect("sales:detail", invoice_id=invoice.pk)


@login_required
@tenant_permission_required("business.manage")
def invoice_settings(request):
    profile = SellerProfile.objects.filter(tenant=request.tenant).first()
    form = SellerProfileForm(request.POST or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        try:
            save_seller_profile(
                tenant=request.tenant,
                actor=request.user,
                values=form.cleaned_data,
                correlation_id=request.request_id,
            )
        except ValidationError as error:
            form.add_error(None, error.messages)
        else:
            messages.success(request, "Invoice settings saved.")
            return redirect("sales:list")
    return render(request, "sales/settings.html", {"form": form})


@login_required
@tenant_permission_required("invoices.view")
def invoice_pdf(request, invoice_id):
    from apps.sales.pdf import render_invoice_pdf

    invoice = get_object_or_404(
        tenant_documents(request).prefetch_related("lines"),
        pk=invoice_id,
        state="issued",
    )
    response = HttpResponse(render_invoice_pdf(invoice), content_type="application/pdf")
    filename = invoice.number.replace("/", "-")
    response["Content-Disposition"] = f'attachment; filename="{filename}.pdf"'
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
