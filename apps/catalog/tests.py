from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.catalog.models import CatalogItem
from apps.inventory.models import StockBalance, StockMovement, Warehouse
from apps.tenants.models import Tenant, TenantMembership


class CatalogManagementTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(
            "owner@example.com", password="correct-horse"
        )
        self.tenant = Tenant.objects.create(name="Northwind", slug="northwind")
        TenantMembership.objects.create(
            tenant=self.tenant, user=self.owner, role=TenantMembership.Role.OWNER
        )
        self.assertTrue(
            self.client.login(email=self.owner.email, password="correct-horse")
        )

    def item(self, *, tenant=None, name="Consulting", sku=None):
        return CatalogItem.objects.create(
            tenant=tenant or self.tenant,
            created_by=self.owner,
            name=name,
            kind=CatalogItem.Kind.SERVICE,
            sku=sku,
        )

    def test_variant_has_own_sku_barcode_and_stock(self):
        parent = self.item(name="Shirt", sku="SHIRT")
        parent.kind = CatalogItem.Kind.PRODUCT
        parent.save(update_fields=["kind"])
        Warehouse.objects.create(
            tenant=self.tenant, code="MAIN", name="Main", created_by=self.owner
        )
        url = reverse("catalog:variant_create", args=[parent.pk])
        self.assertContains(self.client.get(url), "Add product variant")
        data = {
            "name": "Shirt",
            "size": "M",
            "colour": "Blue",
            "sku": "SHIRT-M-BLUE",
            "unit": "pcs",
            "price": "299",
            "hsn_sac": "6109",
            "tax_treatment": "exempt",
            "opening_quantity": "3",
        }
        response = self.client.post(url, data)
        variant = CatalogItem.objects.get(sku="SHIRT-M-BLUE")
        self.assertRedirects(response, reverse("catalog:detail", args=[variant.pk]))
        self.assertEqual(variant.variant_of, parent)
        self.assertEqual(str(StockBalance.objects.get(item=variant).quantity), "3.0000")
        self.assertFalse(StockBalance.objects.filter(item=parent).exists())
        self.assertContains(
            self.client.get(reverse("catalog:barcode_label", args=[variant.pk])),
            "Barcode for SKU SHIRT-M-BLUE",
        )
        self.client.post(url, {**data, "sku": "DUPLICATE", "colour": "blue"})
        self.assertFalse(CatalogItem.objects.filter(sku="DUPLICATE").exists())

    def test_product_barcode_label_is_scoped_to_workspace(self):
        product = self.item(name="Bolts", sku="Ab-01")
        product.kind = CatalogItem.Kind.PRODUCT
        product.save(update_fields=["kind"])
        url = reverse("catalog:barcode_label", args=[product.pk])
        self.assertContains(self.client.get(url), "Print label")
        self.assertContains(self.client.get(url), "Barcode for SKU Ab-01")
        other = Tenant.objects.create(name="Other", slug="other-labels")
        foreign = self.item(tenant=other, sku="Ab-01")
        foreign.kind = CatalogItem.Kind.PRODUCT
        foreign.save(update_fields=["kind"])
        self.assertEqual(
            self.client.get(
                reverse("catalog:barcode_label", args=[foreign.pk])
            ).status_code,
            404,
        )

    def test_opening_quantity_posts_product_stock(self):
        warehouse = Warehouse.objects.create(
            tenant=self.tenant, code="MAIN", name="Main", created_by=self.owner
        )
        data = {
            "name": "Bolts",
            "kind": "product",
            "unit": "pcs",
            "price": "10",
            "hsn_sac": "7318",
            "tax_treatment": "exempt",
            "opening_quantity": "3",
        }
        response = self.client.post(reverse("catalog:create"), data)
        item = CatalogItem.objects.get(name="Bolts")
        self.assertRedirects(response, reverse("catalog:detail", args=[item.pk]))
        stock = StockBalance.objects.get(item=item, warehouse=warehouse)
        self.assertEqual(str(stock.quantity), "3.0000")
        snapshot = self.client.get(reverse("live:events"), {"stock": "1"}).json()
        self.assertEqual(
            snapshot["stock"][str(item.pk)][str(warehouse.pk)]["quantity"], "3.0000"
        )
        self.assertEqual(StockMovement.objects.filter(item=item).count(), 1)

        response = self.client.post(
            reverse("catalog:create"), {**data, "name": "Support", "kind": "service"}
        )
        self.assertContains(response, "Opening stock applies to products.")
        self.assertFalse(CatalogItem.objects.filter(name="Support").exists())

    def test_create_item_with_price_and_tax_setup_and_record_actor(self):
        other_tenant = Tenant.objects.create(name="Contoso", slug="contoso")
        response = self.client.post(
            reverse("catalog:create"),
            {
                "tenant_id": str(other_tenant.pk),
                "name": "  Monthly support  ",
                "kind": CatalogItem.Kind.SERVICE,
                "sku": "SUPPORT-01",
                "description": "  Remote support  ",
                "unit": " hour ",
                "price": "1250.2500",
                "hsn_sac": "998314",
                "tax_treatment": CatalogItem.TaxTreatment.TAXABLE,
                "tax_rate": "18.0000",
            },
            follow=True,
        )

        item = CatalogItem.objects.get(sku="SUPPORT-01")
        self.assertRedirects(
            response, reverse("catalog:detail", kwargs={"item_id": item.pk})
        )
        self.assertEqual(item.tenant, self.tenant)
        self.assertEqual(item.name, "Monthly support")
        self.assertEqual(item.description, "Remote support")
        self.assertEqual(item.unit, "hour")
        self.assertEqual(item.created_by, self.owner)
        self.assertEqual(str(item.price), "1250.2500")
        self.assertEqual(item.tax_treatment, CatalogItem.TaxTreatment.TAXABLE)
        self.assertTrue(item.is_invoice_ready)
        event = AuditEvent.objects.get(entity_id=item.pk)
        self.assertEqual(event.action, "catalog_item.created")
        self.assertEqual(len(event.correlation_id), 32)

    def test_catalog_search_is_tenant_scoped(self):
        visible = self.item(name="Aster Consulting")
        other_tenant = Tenant.objects.create(name="Contoso", slug="contoso")
        hidden = self.item(tenant=other_tenant, name="Aster Global")

        response = self.client.get(reverse("catalog:list"), {"q": "Aster"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, visible.name)
        self.assertNotContains(response, hidden.name)

    def test_sku_is_unique_case_insensitively_per_tenant(self):
        self.item(name="Consulting", sku="Consulting")

        response = self.client.post(
            reverse("catalog:create"),
            {
                "name": "Another service",
                "kind": CatalogItem.Kind.SERVICE,
                "sku": "consulting",
                "description": "",
                "unit": "",
                "price": "100.0000",
                "hsn_sac": "998314",
                "tax_treatment": CatalogItem.TaxTreatment.TAXABLE,
                "tax_rate": "18.0000",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This SKU is already used in this business.")
        self.assertEqual(CatalogItem.objects.count(), 1)

        other_tenant = Tenant.objects.create(name="Contoso", slug="contoso")
        other_item = self.item(tenant=other_tenant, name="Other consulting")
        other_item.sku = "CONSULTING"
        other_item.save(update_fields=["sku"])
        self.assertEqual(
            CatalogItem.objects.filter(
                tenant=other_tenant, sku__iexact="consulting"
            ).count(),
            1,
        )

    def test_forged_item_id_from_another_tenant_is_not_found(self):
        other_tenant = Tenant.objects.create(name="Contoso", slug="contoso")
        other_item = self.item(tenant=other_tenant)

        response = self.client.get(
            reverse("catalog:detail", kwargs={"item_id": other_item.pk})
        )

        self.assertEqual(response.status_code, 404)

    def test_staff_can_view_catalog_but_cannot_manage_items(self):
        staff = get_user_model().objects.create_user(
            "staff@example.com", password="correct-horse"
        )
        TenantMembership.objects.create(
            tenant=self.tenant, user=staff, role=TenantMembership.Role.STAFF
        )
        self.client.logout()
        self.assertTrue(self.client.login(email=staff.email, password="correct-horse"))

        list_response = self.client.get(reverse("catalog:list"))
        create_response = self.client.post(
            reverse("catalog:create"),
            {"name": "Unauthorized", "kind": CatalogItem.Kind.PRODUCT},
        )

        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(create_response.status_code, 403)
        self.assertFalse(CatalogItem.objects.filter(name="Unauthorized").exists())

    def test_catalog_item_can_be_archived_and_restored(self):
        item = self.item()
        archive_url = reverse(
            "catalog:set_active", kwargs={"item_id": item.pk, "active": "false"}
        )
        response = self.client.post(archive_url)

        self.assertRedirects(
            response, reverse("catalog:detail", kwargs={"item_id": item.pk})
        )
        item.refresh_from_db()
        self.assertFalse(item.active)
        self.assertTrue(CatalogItem.objects.filter(pk=item.pk).exists())

        self.client.post(
            reverse("catalog:set_active", kwargs={"item_id": item.pk, "active": "true"})
        )
        item.refresh_from_db()
        self.assertTrue(item.active)
