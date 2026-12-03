from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.customers.permissions import tenant_permission_required
from apps.purchasing.forms import SupplierForm
from apps.purchasing.models import Supplier
from apps.purchasing.services import (
    create_supplier,
    set_supplier_status,
    update_supplier,
)
from apps.tenants.permissions import membership_has_permission


def _active_suppliers(request):
    if request.tenant is None:
        raise PermissionDenied
    return Supplier.objects.filter(tenant=request.tenant)


@login_required
@tenant_permission_required("suppliers.view")
def supplier_list(request):
    suppliers = _active_suppliers(request)
    search = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("status", Supplier.Status.ACTIVE)
    if status not in {"all", *Supplier.Status.values}:
        status = Supplier.Status.ACTIVE
    if status != "all":
        suppliers = suppliers.filter(status=status)
    if search:
        suppliers = suppliers.filter(
            Q(name__icontains=search)
            | Q(company_name__icontains=search)
            | Q(email__icontains=search)
            | Q(phone__icontains=search)
        )

    page_obj = Paginator(suppliers, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "purchasing/supplier_list.html",
        {
            "page_obj": page_obj,
            "search": search,
            "status_filter": status,
            "can_manage_suppliers": membership_has_permission(
                request.tenant_membership, "suppliers.manage"
            ),
        },
    )


@login_required
@tenant_permission_required("suppliers.view")
def supplier_detail(request, supplier_id):
    supplier = get_object_or_404(_active_suppliers(request), pk=supplier_id)
    return render(
        request,
        "purchasing/supplier_detail.html",
        {
            "supplier": supplier,
            "can_manage_suppliers": membership_has_permission(
                request.tenant_membership, "suppliers.manage"
            ),
        },
    )


@login_required
@tenant_permission_required("suppliers.manage")
def supplier_create(request):
    form = SupplierForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        supplier = create_supplier(
            tenant=request.tenant,
            actor=request.user,
            values=form.cleaned_data,
            correlation_id=request.request_id,
        )
        messages.success(request, f"{supplier} was added to your suppliers.")
        return redirect("purchasing:detail", supplier_id=supplier.pk)
    return render(
        request,
        "purchasing/supplier_form.html",
        {"form": form, "is_create": True},
    )


@login_required
@tenant_permission_required("suppliers.manage")
def supplier_update(request, supplier_id):
    supplier = get_object_or_404(_active_suppliers(request), pk=supplier_id)
    form = SupplierForm(
        request.POST if request.method == "POST" else None, instance=supplier
    )
    if request.method == "POST" and form.is_valid():
        supplier = update_supplier(
            tenant=request.tenant,
            actor=request.user,
            supplier_id=supplier.pk,
            values=form.cleaned_data,
            correlation_id=request.request_id,
        )
        messages.success(request, f"{supplier} was updated.")
        return redirect("purchasing:detail", supplier_id=supplier.pk)
    return render(
        request,
        "purchasing/supplier_form.html",
        {"form": form, "supplier": supplier, "is_create": False},
    )


@login_required
@require_POST
@tenant_permission_required("suppliers.manage")
def supplier_set_status(request, supplier_id, status):
    if status not in {Supplier.Status.ACTIVE, Supplier.Status.INACTIVE}:
        raise PermissionDenied
    supplier = set_supplier_status(
        tenant=request.tenant,
        actor=request.user,
        supplier_id=supplier_id,
        status=status,
        correlation_id=request.request_id,
    )
    state_label = "restored" if status == Supplier.Status.ACTIVE else "archived"
    messages.success(request, f"{supplier} was {state_label}.")
    return redirect("purchasing:detail", supplier_id=supplier.pk)
