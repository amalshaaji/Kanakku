from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.customers.permissions import tenant_permission_required
from apps.inventory.dispatches import (
    dispatch_goods,
    invoice_dispatch_lines,
    reverse_dispatch,
)
from apps.inventory.forms import DispatchForm, DispatchLineFormSet, DispatchReversalForm
from apps.inventory.models import BatchMovement, SalesDispatch, Warehouse
from apps.inventory.views import common
from apps.sales.models import Invoice
from apps.sales.services import today_for


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("inventory.manage")
def dispatch_create(request, invoice_id):
    invoice = get_object_or_404(
        Invoice, tenant=request.tenant, pk=invoice_id, state="issued", kind="invoice"
    )
    rows = [
        row for row in invoice_dispatch_lines(invoice) if row.remaining_quantity > 0
    ]
    bound = request.POST if request.method == "POST" else None
    form = DispatchForm(
        bound,
        tenant=request.tenant,
        initial={"dispatched_on": today_for(request.tenant)},
    )
    lines = DispatchLineFormSet(
        bound, prefix="lines", initial=[{"invoice_line_id": row.pk} for row in rows]
    )
    for index, line_form in enumerate(lines):
        line_form.invoice_line = rows[index] if index < len(rows) else None
    if request.method == "POST":
        header_valid, lines_valid = form.is_valid(), lines.is_valid()
        if header_valid and lines_valid:
            data = form.cleaned_data
            try:
                obj = dispatch_goods(
                    tenant=request.tenant,
                    actor=request.user,
                    invoice_id=invoice.pk,
                    warehouse_id=data["warehouse"].pk,
                    dispatched_on=data["dispatched_on"],
                    reference=data["reference"],
                    notes=data["notes"],
                    goods_dispatched=data["goods_dispatched"],
                    key=data["key"],
                    lines=[
                        {
                            "invoice_line_id": row.cleaned_data["invoice_line_id"],
                            "quantity": row.cleaned_data["quantity"],
                        }
                        for row in lines
                        if row.cleaned_data.get("quantity")
                    ],
                    correlation_id=request.request_id,
                )
            except ValidationError as error:
                form.add_error(None, " ".join(error.messages))
            else:
                messages.success(request, "Sales dispatch posted and stock updated.")
                return redirect("inventory:dispatch_detail", dispatch_id=obj.pk)
    return render(
        request,
        "inventory/dispatch_form.html",
        common(
            request,
            invoice=invoice,
            form=form,
            line_formset=lines,
            has_remaining=bool(rows),
        ),
    )


def tenant_dispatches(request):
    return SalesDispatch.objects.filter(tenant=request.tenant).select_related(
        "invoice", "warehouse", "created_by", "reversal__created_by"
    )


@login_required
@require_GET
@tenant_permission_required("inventory.view")
def dispatch_list(request):
    query = tenant_dispatches(request)
    search = request.GET.get("q", "").strip()[:100]
    if search:
        query = query.filter(
            Q(reference__icontains=search)
            | Q(invoice__number__icontains=search)
            | Q(invoice__buyer_snapshot__name__icontains=search)
        )
    wh = request.GET.get("warehouse", "")
    if wh:
        try:
            query = query.filter(warehouse_id=wh)
        except ValidationError:
            query = query.none()
    return render(
        request,
        "inventory/dispatch_list.html",
        common(
            request,
            page_obj=Paginator(query, 25).get_page(request.GET.get("page")),
            search=search,
            selected_warehouse=wh,
            warehouses=Warehouse.objects.filter(tenant=request.tenant),
        ),
    )


def dispatch_return_lines(dispatch):
    return dispatch.lines.select_related("invoice_line").annotate(
        returnable_quantity=F("quantity")
        - Sum(
            "stockmovement__quantity",
            filter=Q(stockmovement__kind="dispatch_reverse"),
            default=0,
        )
    )


def dispatch_batch_history(dispatch):
    return (
        BatchMovement.objects.filter(
            movement__tenant_id=dispatch.tenant_id,
            movement__dispatch_line__dispatch=dispatch,
        )
        .select_related("receipt_line__receipt", "movement")
        .order_by("movement__created_at", "pk")
    )


@login_required
@require_GET
@tenant_permission_required("inventory.view")
def dispatch_detail(request, dispatch_id):
    obj = get_object_or_404(tenant_dispatches(request), pk=dispatch_id)
    return render(
        request,
        "inventory/dispatch_detail.html",
        common(
            request,
            dispatch=obj,
            lines=dispatch_return_lines(obj),
            batch_history=dispatch_batch_history(obj),
            form=DispatchReversalForm(),
        ),
    )


@login_required
@require_POST
@tenant_permission_required("inventory.manage")
def dispatch_reverse(request, dispatch_id):
    obj = get_object_or_404(tenant_dispatches(request), pk=dispatch_id)
    form = DispatchReversalForm(request.POST)
    return_lines = list(dispatch_return_lines(obj))
    quantities = {
        str(line.pk): request.POST[f"return_{line.pk}"].strip()
        for line in return_lines
        if request.POST.get(f"return_{line.pk}", "").strip()
    }
    if form.is_valid():
        try:
            reverse_dispatch(
                tenant=request.tenant,
                actor=request.user,
                dispatch_id=obj.pk,
                reason=form.cleaned_data["reason"],
                goods_returned=form.cleaned_data["goods_returned"],
                key=form.cleaned_data["key"],
                quantities=quantities
                if request.POST.get("mode") == "partial"
                else None,
                correlation_id=request.request_id,
            )
        except ValidationError as error:
            form.add_error(None, " ".join(error.messages))
        else:
            messages.success(
                request,
                "Returned stock restored to the original warehouse.",
            )
            return redirect("inventory:dispatch_detail", dispatch_id=obj.pk)
    return render(
        request,
        "inventory/dispatch_detail.html",
        common(
            request,
            dispatch=obj,
            lines=dispatch_return_lines(obj),
            batch_history=dispatch_batch_history(obj),
            form=form,
        ),
        status=400,
    )
