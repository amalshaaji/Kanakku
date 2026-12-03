from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404

from apps.audit.services import record_event
from apps.purchasing.models import Supplier
from apps.tenants.models import Tenant, TenantMembership
from apps.tenants.permissions import membership_has_permission

EDITABLE_FIELDS = (
    "name",
    "company_name",
    "email",
    "phone",
    "address",
    "country",
)


def create_supplier(*, tenant, actor, values, correlation_id=""):
    with transaction.atomic():
        _require_supplier_permission(tenant=tenant, actor=actor)
        supplier_values = {field: values[field] for field in EDITABLE_FIELDS}
        supplier = Supplier.objects.create(
            tenant=tenant,
            created_by=actor,
            updated_by=actor,
            **supplier_values,
        )
        record_event(
            tenant=tenant,
            actor=actor,
            action="supplier.created",
            entity_type="supplier",
            entity_id=supplier.pk,
            correlation_id=correlation_id,
        )
    return supplier


def update_supplier(*, tenant, actor, supplier_id, values, correlation_id=""):
    with transaction.atomic():
        _require_supplier_permission(tenant=tenant, actor=actor)
        supplier = get_object_or_404(
            Supplier.objects.select_for_update(), pk=supplier_id, tenant=tenant
        )
        for field in EDITABLE_FIELDS:
            setattr(supplier, field, values[field])
        supplier.updated_by = actor
        supplier.save(update_fields=[*EDITABLE_FIELDS, "updated_by", "updated_at"])
        record_event(
            tenant=tenant,
            actor=actor,
            action="supplier.updated",
            entity_type="supplier",
            entity_id=supplier.pk,
            correlation_id=correlation_id,
        )
    return supplier


def set_supplier_status(*, tenant, actor, supplier_id, status, correlation_id=""):
    if status not in Supplier.Status.values:
        raise ValueError("Invalid supplier status.")
    with transaction.atomic():
        _require_supplier_permission(tenant=tenant, actor=actor)
        supplier = get_object_or_404(
            Supplier.objects.select_for_update(), pk=supplier_id, tenant=tenant
        )
        supplier.status = status
        supplier.updated_by = actor
        supplier.save(update_fields=["status", "updated_by", "updated_at"])
        action = (
            "supplier.restored"
            if status == Supplier.Status.ACTIVE
            else "supplier.archived"
        )
        record_event(
            tenant=tenant,
            actor=actor,
            action=action,
            entity_type="supplier",
            entity_id=supplier.pk,
            correlation_id=correlation_id,
            metadata={"status": status},
        )
    return supplier


def _require_supplier_permission(*, tenant, actor):
    if tenant is None or not getattr(actor, "is_active", False):
        raise PermissionDenied
    Tenant.objects.select_for_update().get(pk=tenant.pk)
    membership = TenantMembership.objects.filter(
        tenant=tenant,
        user=actor,
        status=TenantMembership.Status.ACTIVE,
        tenant__status=Tenant.Status.ACTIVE,
    ).first()
    if not membership_has_permission(membership, "suppliers.manage"):
        raise PermissionDenied
