import uuid
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.customers.permissions import tenant_permission_required
from apps.inventory.forms import (
    AdjustmentForm,
    AdjustmentReviewForm,
    ReceiptForm,
    ReceiptLineFormSet,
    ReorderForm,
    ReversalForm,
    TransferForm,
    WarehouseForm,
)
from apps.inventory.models import (
    GoodsReceipt,
    GoodsReceiptLine,
    StockAdjustment,
    StockBalance,
    StockMovement,
    StockTransfer,
    Warehouse,
)
from apps.inventory.selectors import receipt_lines
from apps.inventory.services import (
    adjust_stock,
    receive_goods,
    reverse_receipt,
    save_warehouse,
    set_reorder_point,
    transfer_stock,
)
from apps.purchasing.models import PurchaseOrder
from apps.sales.services import today_for
from apps.tenants.permissions import membership_has_permission


def common(request, **context):
    return {
        "can_manage": membership_has_permission(
            request.tenant_membership, "inventory.manage"
        ),
        **context,
    }


def filtered(request, query, historical=False):
    value = request.GET.get("warehouse", "")
    if value:
        try:
            query = query.filter(warehouse_id=uuid.UUID(value))
        except (ValueError, TypeError):
            query = query.none()
    search = request.GET.get("q", "").strip()[:100]
    if search:
        matches = Q(item__name__icontains=search) | Q(item__sku__icontains=search)
        if historical:
            matches |= Q(item_name__icontains=search)
        query = query.filter(matches)
    return query, value, search


@login_required
@require_GET
@tenant_permission_required("inventory.view")
def stock_list(request):
    stocks = StockBalance.objects.filter(tenant=request.tenant).select_related(
        "warehouse", "item"
    )
    low = Q(
        warehouse__active=True,
        item__active=True,
        reorder_point__gt=0,
        quantity__lte=F("reorder_point"),
    )
    low_count = stocks.filter(low).count()
    stocks, wh, search = filtered(request, stocks)
    if request.GET.get("low") == "1":
        stocks = stocks.filter(low)
    return render(
        request,
        "inventory/stock_list.html",
        common(
            request,
            page_obj=Paginator(
                stocks.order_by("warehouse__code", "item__name", "id"), 25
            ).get_page(request.GET.get("page")),
            warehouses=Warehouse.objects.filter(tenant=request.tenant),
            selected_warehouse=wh,
            search=search,
            low_only=request.GET.get("low") == "1",
            low_count=low_count,
            can_reorder=membership_has_permission(
                request.tenant_membership, "purchase_orders.manage"
            ),
        ),
    )


@login_required
@require_GET
@tenant_permission_required("inventory.view")
def warehouse_list(request):
    return render(
        request,
        "inventory/warehouse_list.html",
        common(
            request,
            page_obj=Paginator(
                Warehouse.objects.filter(tenant=request.tenant), 25
            ).get_page(request.GET.get("page")),
        ),
    )


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("inventory.manage")
def warehouse_edit(request, warehouse_id=None):
    obj = (
        get_object_or_404(Warehouse, tenant=request.tenant, pk=warehouse_id)
        if warehouse_id
        else None
    )
    initial = (
        {
            field: getattr(obj, field)
            for field in ["code", "name", "address", "active", "revision"]
        }
        if obj
        else {}
    )
    form = WarehouseForm(
        request.POST if request.method == "POST" else None, initial=initial
    )
    if request.method == "POST" and form.is_valid():
        try:
            save_warehouse(
                tenant=request.tenant,
                actor=request.user,
                values=form.payload(),
                key=form.cleaned_data["key"],
                warehouse_id=obj.pk if obj else None,
                revision=form.cleaned_data.get("revision"),
                correlation_id=request.request_id,
            )
        except ValidationError as error:
            form.add_error(None, " ".join(error.messages))
        else:
            messages.success(request, "Warehouse saved.")
            return redirect("inventory:warehouses")
    return render(
        request,
        "inventory/form.html",
        common(
            request,
            form=form,
            heading="Edit warehouse" if obj else "New warehouse",
            button="Save warehouse",
            back="inventory:warehouses",
        ),
    )


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("inventory.manage")
def receive(request, order_id):
    order = get_object_or_404(PurchaseOrder, tenant=request.tenant, pk=order_id)
    if order.status != "issued":
        messages.error(
            request, "Goods can only be received against an issued purchase order."
        )
        return redirect("purchase_orders:detail", order_id=order.pk)
    rows = [line for line in receipt_lines(order) if line.remaining_quantity > 0]
    bound = request.POST if request.method == "POST" else None
    form = ReceiptForm(
        bound, tenant=request.tenant, initial={"received_on": today_for(request.tenant)}
    )
    lines = ReceiptLineFormSet(
        bound, prefix="lines", initial=[{"order_line_id": line.pk} for line in rows]
    )
    for index, line_form in enumerate(lines):
        line_form.order_line = rows[index] if index < len(rows) else None
    if request.method == "POST":
        header_valid = form.is_valid()
        lines_valid = lines.is_valid()
        if header_valid and lines_valid:
            payload = [
                {
                    "order_line_id": line.cleaned_data["order_line_id"],
                    "quantity": line.cleaned_data["quantity"],
                    **{
                        field: line.cleaned_data[field]
                        for field in ("batch_code", "expires_on")
                        if line.cleaned_data.get(field)
                    },
                }
                for line in lines
                if line.cleaned_data.get("quantity")
            ]
            try:
                obj = receive_goods(
                    tenant=request.tenant,
                    actor=request.user,
                    order_id=order.pk,
                    warehouse_id=form.cleaned_data["warehouse"].pk,
                    received_on=form.cleaned_data["received_on"],
                    reference=form.cleaned_data["reference"],
                    notes=form.cleaned_data["notes"],
                    lines=payload,
                    key=form.cleaned_data["key"],
                    correlation_id=request.request_id,
                )
            except ValidationError as error:
                form.add_error(None, " ".join(error.messages))
            else:
                messages.success(request, "Goods received and stock updated.")
                return redirect("inventory:receipt_detail", receipt_id=obj.pk)
    return render(
        request,
        "inventory/receive.html",
        common(
            request,
            order=order,
            form=form,
            line_formset=lines,
            has_remaining=bool(rows),
        ),
    )


@login_required
@require_GET
@tenant_permission_required("inventory.view")
def batch_register(request):
    today = today_for(request.tenant)
    search = request.GET.get("q", "").strip()[:100]
    expiry = request.GET.get("expiry", "all")
    if expiry not in {"all", "expired", "soon"}:
        expiry = "all"
    lines = (
        GoodsReceiptLine.objects.filter(
            receipt__tenant=request.tenant, receipt__reversed_at__isnull=True
        )
        .exclude(batch_code="")
        .annotate(tracked_remaining=Sum("batch_movements__quantity"))
        .select_related("receipt__warehouse", "order_line__item")
    )
    if search:
        lines = lines.filter(
            Q(batch_code__icontains=search)
            | Q(order_line__description__icontains=search)
            | Q(order_line__item__sku__icontains=search)
        )
    if expiry == "expired":
        lines = lines.filter(expires_on__lt=today)
    elif expiry == "soon":
        lines = lines.filter(expires_on__range=(today, today + timedelta(days=30)))
    return render(
        request,
        "inventory/batch_register.html",
        common(
            request,
            page_obj=Paginator(
                lines.order_by("expires_on", "-receipt__received_on", "pk"), 25
            ).get_page(request.GET.get("page")),
            search=search,
            expiry=expiry,
            today=today,
        ),
    )


@login_required
@require_GET
@tenant_permission_required("inventory.view")
def receipt_detail(request, receipt_id):
    receipt = get_object_or_404(
        GoodsReceipt.objects.select_related("order", "warehouse"),
        tenant=request.tenant,
        pk=receipt_id,
    )
    return render(
        request,
        "inventory/receipt_detail.html",
        common(
            request,
            receipt=receipt,
            lines=receipt.lines.select_related("order_line"),
            form=ReversalForm(),
        ),
    )


@login_required
@require_POST
@tenant_permission_required("inventory.manage")
def receipt_reverse(request, receipt_id):
    receipt = get_object_or_404(
        GoodsReceipt.objects.select_related("order", "warehouse"),
        tenant=request.tenant,
        pk=receipt_id,
    )
    form = ReversalForm(request.POST)
    if form.is_valid():
        try:
            reverse_receipt(
                tenant=request.tenant,
                actor=request.user,
                receipt_id=receipt.pk,
                reason=form.cleaned_data["reason"],
                key=form.cleaned_data["key"],
                correlation_id=request.request_id,
            )
        except ValidationError as error:
            form.add_error(None, " ".join(error.messages))
        else:
            messages.success(
                request,
                "Receipt reversed. Stock and order quantities have been updated.",
            )
            return redirect("inventory:receipt_detail", receipt_id=receipt.pk)
    receipt.refresh_from_db()
    return render(
        request,
        "inventory/receipt_detail.html",
        common(
            request,
            receipt=receipt,
            lines=receipt.lines.select_related("order_line"),
            form=form,
        ),
        status=400,
    )


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("inventory.manage")
def transfer(request):
    form = TransferForm(
        request.POST if request.method == "POST" else None, tenant=request.tenant
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            obj = transfer_stock(
                tenant=request.tenant,
                actor=request.user,
                source_id=data["source"].pk,
                destination_id=data["destination"].pk,
                item_id=data["item"].pk,
                quantity=data["quantity"],
                notes=data["notes"],
                key=data["key"],
                correlation_id=request.request_id,
            )
        except ValidationError as error:
            form.add_error(None, " ".join(error.messages))
        else:
            messages.success(request, "Stock transferred.")
            return redirect("inventory:transfer_detail", transfer_id=obj.pk)
    return render(
        request,
        "inventory/form.html",
        common(
            request,
            form=form,
            heading="Transfer stock",
            button="Post transfer",
            back="inventory:stock",
            description=(
                "Moves stock between two warehouses in one transaction. This "
                "records a completed movement; it does not arrange transport."
            ),
        ),
    )


@login_required
@require_GET
@tenant_permission_required("inventory.view")
def transfer_detail(request, transfer_id):
    obj = get_object_or_404(
        StockTransfer.objects.select_related("source", "destination"),
        tenant=request.tenant,
        pk=transfer_id,
    )
    return render(
        request, "inventory/transfer_detail.html", common(request, transfer=obj)
    )


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("inventory.manage")
def reorder(request):
    form = ReorderForm(
        request.POST if request.method == "POST" else None, tenant=request.tenant
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            set_reorder_point(
                tenant=request.tenant,
                actor=request.user,
                warehouse_id=data["warehouse"].pk,
                item_id=data["item"].pk,
                reorder_point=data["reorder_point"],
                key=data["key"],
                correlation_id=request.request_id,
            )
        except ValidationError as error:
            form.add_error(None, " ".join(error.messages))
        else:
            messages.success(request, "Reorder point saved.")
            return redirect("inventory:stock")
    return render(
        request,
        "inventory/form.html",
        common(
            request,
            form=form,
            heading="Set reorder point",
            button="Save reorder point",
            back="inventory:stock",
            description=(
                "Low-stock alerts appear in Inventory when the balance is at or "
                "below a positive reorder point."
            ),
        ),
    )


@login_required
@require_GET
@tenant_permission_required("inventory.view")
def movement_list(request):
    rows = StockMovement.objects.filter(tenant=request.tenant).select_related(
        "warehouse",
        "item",
        "receipt_line__receipt",
        "transfer",
        "adjustment",
        "dispatch_line__dispatch",
    )
    rows, wh, search = filtered(request, rows, historical=True)
    return render(
        request,
        "inventory/movement_list.html",
        common(
            request,
            page_obj=Paginator(rows, 25).get_page(request.GET.get("page")),
            warehouses=Warehouse.objects.filter(tenant=request.tenant),
            selected_warehouse=wh,
            search=search,
        ),
    )


@login_required
@require_http_methods(["GET", "POST"])
@tenant_permission_required("inventory.manage")
def adjustment_create(request, kind):
    posting = request.method == "POST" and request.POST.get("stage") == "post"
    form_class = AdjustmentReviewForm if posting else AdjustmentForm
    form = form_class(
        request.POST if request.method == "POST" else None, tenant=request.tenant
    )
    review = None
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        if kind == "opening" and data["quantity"] == 0:
            form.add_error("quantity", "Opening stock must be greater than zero.")
        elif posting:
            try:
                obj = adjust_stock(
                    tenant=request.tenant,
                    actor=request.user,
                    warehouse_id=data["warehouse"].pk,
                    item_id=data["item"].pk,
                    kind=kind,
                    quantity=data["quantity"],
                    reason=data["reason"],
                    expected_revision=data["expected_revision"],
                    expected_quantity=data["expected_quantity"],
                    expected_unit=data["expected_unit"],
                    unit_cost=data.get("unit_cost"),
                    key=data["key"],
                    correlation_id=request.request_id,
                )
            except ValidationError as error:
                form.add_error(None, " ".join(error.messages))
            else:
                messages.success(request, "Stock adjustment recorded.")
                return redirect("inventory:adjustment_detail", adjustment_id=obj.pk)
        else:
            row = StockBalance.objects.filter(
                tenant=request.tenant, warehouse=data["warehouse"], item=data["item"]
            ).first()
            before = row.quantity if row else 0
            review = {
                **data,
                "before": before,
                "difference": data["quantity"] - before,
                "unit": data["item"].unit,
                "current_average_cost": (row.average_unit_cost if row else None),
                "has_unit_cost": data.get("unit_cost") is not None,
            }
            form = AdjustmentReviewForm(
                initial={
                    **data,
                    "expected_revision": row.revision if row else 0,
                    "expected_quantity": before,
                    "expected_unit": data["item"].unit,
                    "unit_cost": data.get("unit_cost"),
                },
                tenant=request.tenant,
            )
    heading = "Opening stock" if kind == "opening" else "Stocktake"
    return render(
        request,
        "inventory/adjustment_form.html",
        common(request, form=form, review=review, heading=heading, kind=kind),
    )


@login_required
@require_GET
@tenant_permission_required("inventory.view")
def adjustment_list(request):
    rows = StockAdjustment.objects.filter(tenant=request.tenant).select_related(
        "warehouse", "item"
    )
    rows, wh, search = filtered(request, rows, historical=True)
    return render(
        request,
        "inventory/adjustment_list.html",
        common(
            request,
            page_obj=Paginator(rows, 25).get_page(request.GET.get("page")),
            warehouses=Warehouse.objects.filter(tenant=request.tenant),
            selected_warehouse=wh,
            search=search,
        ),
    )


@login_required
@require_GET
@tenant_permission_required("inventory.view")
def adjustment_detail(request, adjustment_id):
    obj = get_object_or_404(
        StockAdjustment.objects.select_related("warehouse", "created_by"),
        tenant=request.tenant,
        pk=adjustment_id,
    )
    return render(
        request, "inventory/adjustment_detail.html", common(request, adjustment=obj)
    )
