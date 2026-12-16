from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.audit.services import record_event
from apps.catalog.models import CatalogItem
from apps.inventory.models import StockBalance
from apps.purchasing.models import PurchaseOrderLine
from apps.sales.models import InvoiceLine
from apps.tenants.models import Tenant, TenantMembership
from apps.tenants.permissions import membership_has_permission

EDITABLE_FIELDS = (
    "name",
    "kind",
    "sku",
    "description",
    "unit",
    "price",
    "hsn_sac",
    "tax_treatment",
    "tax_rate",
)


def create_catalog_item(*, tenant, actor, values, variant_of=None, correlation_id=""):
    with transaction.atomic():
        _require_catalog_permission(tenant=tenant, actor=actor)
        fields = _editable_values(values)
        item = CatalogItem(tenant=tenant, created_by=actor, updated_by=actor, **fields)
        if variant_of is not None:
            item.variant_of = CatalogItem.objects.filter(
                pk=variant_of.pk,
                tenant=tenant,
                active=True,
                kind=CatalogItem.Kind.PRODUCT,
                variant_of__isnull=True,
            ).first()
            if item.variant_of is None:
                raise ValidationError(
                    "Choose an active parent product in this workspace."
                )
            item.size = values["size"]
            item.colour = values["colour"]
            options = " / ".join(
                option for option in (item.size, item.colour) if option
            )
            item.name = f"{item.name} · {options}"
        item.full_clean()
        item.save()
        record_event(
            tenant=tenant,
            actor=actor,
            action="catalog_item.created",
            entity_type="catalog_item",
            entity_id=item.pk,
            correlation_id=correlation_id,
            metadata={"kind": item.kind},
        )
    return item


def update_catalog_item(*, tenant, actor, item_id, values, correlation_id=""):
    with transaction.atomic():
        _require_catalog_permission(tenant=tenant, actor=actor)
        item = CatalogItem.objects.select_for_update().get(pk=item_id, tenant=tenant)
        editable = _editable_values(values)
        if editable["kind"] != CatalogItem.Kind.PRODUCT and item.variants.exists():
            raise ValidationError("A product with variants must remain a product.")
        if (editable["unit"] != item.unit or editable["kind"] != item.kind) and (
            StockBalance.objects.filter(tenant=tenant, item=item).exists()
            or PurchaseOrderLine.objects.filter(
                item=item, order__tenant=tenant, order__status="issued"
            ).exists()
            or InvoiceLine.objects.filter(
                tenant=tenant, item=item, invoice__state="issued"
            ).exists()
        ):
            raise ValidationError(
                "Product type and unit cannot change after an issued purchase "
                "order, issued sales document or stock setup. "
                "Create a separate catalog item for a "
                "different unit."
            )
        for field, value in editable.items():
            setattr(item, field, value)
        item.updated_by = actor
        item.full_clean()
        item.save(update_fields=[*EDITABLE_FIELDS, "updated_by", "updated_at"])
        record_event(
            tenant=tenant,
            actor=actor,
            action="catalog_item.updated",
            entity_type="catalog_item",
            entity_id=item.pk,
            correlation_id=correlation_id,
            metadata={"kind": item.kind},
        )
    return item


def set_catalog_item_active(*, tenant, actor, item_id, active, correlation_id=""):
    with transaction.atomic():
        _require_catalog_permission(tenant=tenant, actor=actor)
        item = CatalogItem.objects.select_for_update().get(pk=item_id, tenant=tenant)
        item.active = active
        item.updated_by = actor
        if not active:
            item.storefront_published = False
        item.save(
            update_fields=["active", "storefront_published", "updated_by", "updated_at"]
        )
        record_event(
            tenant=tenant,
            actor=actor,
            action="catalog_item.restored" if active else "catalog_item.archived",
            entity_type="catalog_item",
            entity_id=item.pk,
            correlation_id=correlation_id,
            metadata={"active": active},
        )
    return item


def _editable_values(values):
    fields = {field: values[field] for field in EDITABLE_FIELDS}
    for field in ("price", "tax_rate"):
        if isinstance(fields[field], (float, bool)):
            raise ValidationError({field: "Use an exact decimal value."})
    return fields


def _require_catalog_permission(*, tenant, actor):
    # Serialize type/unit edits with invoice issuance and stock posting.
    tenant = (
        Tenant.objects.select_for_update()
        .filter(pk=tenant.pk, status=Tenant.Status.ACTIVE)
        .first()
    )
    if tenant is None:
        raise PermissionDenied
    membership = (
        TenantMembership.objects.select_for_update()
        .filter(
            tenant=tenant,
            user=actor,
            user__is_active=True,
            status=TenantMembership.Status.ACTIVE,
            tenant__status=Tenant.Status.ACTIVE,
        )
        .first()
    )
    if not membership_has_permission(membership, "catalog.manage"):
        raise PermissionDenied


def set_storefront_publication(*, tenant, actor, item_id, published, correlation_id=""):
    with transaction.atomic():
        _require_catalog_permission(tenant=tenant, actor=actor)
        item = CatalogItem.objects.select_for_update().get(pk=item_id, tenant=tenant)
        if published and (
            not item.active
            or item.kind != CatalogItem.Kind.PRODUCT
            or item.price is None
        ):
            raise ValidationError("Only active products with a price can be published.")
        if item.storefront_published != published:
            item.storefront_published = published
            item.save(update_fields=["storefront_published", "updated_at"])
            record_event(
                tenant=tenant,
                actor=actor,
                action="catalog_item.storefront_publication_changed",
                entity_type="catalog_item",
                entity_id=item.pk,
                correlation_id=correlation_id,
                metadata={"published": published},
            )
