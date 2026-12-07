from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit.models import AuditEvent
from apps.catalog.models import CatalogItem
from apps.customers.permissions import tenant_permission_required
from apps.inventory.selectors import order_lines_with_receipts
from apps.purchasing.forms import (
    OrderActionForm,
    OrderCancelForm,
    PurchaseLineFormSet,
    PurchaseOrderForm,
)
from apps.purchasing.models import PurchaseOrder
from apps.purchasing.orders import save_order, transition_order
from apps.sales.services import today_for
from apps.tenants.permissions import membership_has_permission


def documents(request):
    return PurchaseOrder.objects.filter(tenant=request.tenant).select_related(
        "supplier"
    )


@login_required
@require_GET
@tenant_permission_required("purchase_orders.view")
def order_list(request):
    orders = documents(request)
    search = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("status", "all")
    if status not in ["all", *PurchaseOrder.Status.values]:
        status = "all"
    if status != "all":
        orders = orders.filter(status=status)
    if search:
        orders = orders.filter(
            Q(number__icontains=search)
            | Q(reference__icontains=search)
            | Q(supplier_snapshot__name__icontains=search)
            | Q(supplier_snapshot__company_name__icontains=search)
        )
    return render(
        request,
        "purchasing/order_list.html",
        {
            "page_obj": Paginator(orders, 25).get_page(request.GET.get("page")),
            "search": search,
            "status_filter": status,
            "can_manage": membership_has_permission(
                request.tenant_membership, "purchase_orders.manage"
            ),
        },
    )


def detail_context(request, order, **extra):
    lines = list(order_lines_with_receipts(order))
    for line in lines:
        line.remaining_quantity = line.quantity - line.received_quantity
        line.stockable = line.item.kind == "product"
    return {
        "order": order,
        "lines": lines,
        "can_receive": order.status == "issued"
        and membership_has_permission(request.tenant_membership, "inventory.manage")
        and any(line.stockable and line.remaining_quantity > 0 for line in lines),
        "goods_receipts": order.goods_receipts.filter(
            tenant=request.tenant
        ).select_related("warehouse"),
        "can_manage": membership_has_permission(
            request.tenant_membership, "purchase_orders.manage"
        ),
        "issue_form": OrderActionForm(
            initial={"revision": order.revision}, auto_id="issue_%s"
        ),
        "cancel_form": OrderCancelForm(
            initial={"revision": order.revision}, auto_id="cancel_%s"
        ),
        "history": AuditEvent.objects.filter(
            tenant=request.tenant, entity_type="purchase_order", entity_id=order.pk
        ).order_by("-created_at")[:50],
        **extra,
    }


@login_required
@require_GET
@tenant_permission_required("purchase_orders.view")
def order_detail(request, order_id):
    order = get_object_or_404(documents(request), pk=order_id)
    return render(
        request, "purchasing/order_detail.html", detail_context(request, order)
    )


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("purchase_orders.manage")
def order_edit(request, order_id=None):
    order = get_object_or_404(documents(request), pk=order_id) if order_id else None
    if order and order.status != "draft":
        messages.error(request, "Only draft purchase orders can be edited.")
        return redirect("purchase_orders:detail", order_id=order.pk)
    initial = {"order_date": today_for(request.tenant)}
    line_initial = []
    if not order and request.method == "GET" and request.GET.get("item"):
        item = get_object_or_404(
            CatalogItem,
            tenant=request.tenant,
            pk=request.GET.get("item"),
            active=True,
            kind="product",
        )
        line_initial = [{"item": item.pk, "quantity": 1, "unit_price": item.price or 0}]
    if order:
        initial.update(
            {
                field: getattr(order, field)
                for field in [
                    "revision",
                    "order_date",
                    "expected_on",
                    "reference",
                    "delivery_address",
                    "notes",
                ]
            }
        )
        initial["supplier"] = order.supplier_id
        line_initial = [
            {
                "item": line.item_id,
                "quantity": line.quantity,
                "unit_price": line.unit_price,
            }
            for line in order.lines.all()
        ]
    bound = request.POST if request.method == "POST" else None
    form = PurchaseOrderForm(bound, tenant=request.tenant, initial=initial)
    item_choices = CatalogItem.objects.filter(
        tenant=request.tenant, active=True
    ).only("id", "name").order_by("name")
    line_item_choices = [(item.pk, item.name) for item in item_choices]
    lines = PurchaseLineFormSet(
        bound,
        prefix="lines",
        initial=line_initial,
        form_kwargs={"tenant": request.tenant, "item_choices": line_item_choices},
    )
    if request.method == "POST":
        header_valid = form.is_valid()
        lines_valid = lines.is_valid()
        if header_valid and lines_valid:
            try:
                order = save_order(
                    tenant=request.tenant,
                    actor=request.user,
                    data=form.payload(),
                    lines=[
                        line.payload()
                        for line in lines
                        if line.cleaned_data and not line.cleaned_data.get("DELETE")
                    ],
                    key=form.cleaned_data["key"],
                    order_id=order.pk if order else None,
                    revision=form.cleaned_data.get("revision"),
                    correlation_id=request.request_id,
                )
            except ValidationError as error:
                form.add_error(None, " ".join(error.messages))
            else:
                messages.success(request, "Purchase order draft saved.")
                return redirect("purchase_orders:detail", order_id=order.pk)
    return render(
        request,
        "purchasing/order_form.html",
        {"form": form, "line_formset": lines, "order": order},
    )


@login_required
@require_POST
@tenant_permission_required("purchase_orders.manage")
def order_action(request, order_id, action):
    order = get_object_or_404(documents(request), pk=order_id)
    form = (OrderActionForm if action == "issue" else OrderCancelForm)(
        request.POST, auto_id=f"{action}_%s"
    )
    if form.is_valid():
        try:
            transition_order(
                tenant=request.tenant,
                actor=request.user,
                order_id=order.pk,
                action=action,
                key=form.cleaned_data["key"],
                revision=form.cleaned_data["revision"],
                reason=form.cleaned_data.get("reason", ""),
                correlation_id=request.request_id,
            )
        except ValidationError as error:
            form.add_error(None, " ".join(error.messages))
        else:
            messages.success(
                request,
                "Purchase order issued."
                if action == "issue"
                else "Purchase order cancelled.",
            )
            return redirect("purchase_orders:detail", order_id=order.pk)
    order.refresh_from_db()
    return render(
        request,
        "purchasing/order_detail.html",
        detail_context(
            request,
            order,
            **{
                "issue_form" if action == "issue" else "cancel_form": form,
                "action_errors": form.errors,
            },
        ),
        status=400,
    )
