from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.purchasing.models import Supplier
from apps.purchasing.services import create_supplier
from apps.tenants.models import Tenant, TenantMembership


class SupplierManagementTests(TestCase):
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

    def supplier(self, *, tenant=None, name="Northwind Supplier"):
        return Supplier.objects.create(
            tenant=tenant or self.tenant,
            created_by=self.owner,
            name=name,
        )

    def test_supplier_creation_is_scoped_and_records_actor(self):
        response = self.client.post(
            reverse("purchasing:create"),
            {
                "name": "  Priya Nair  ",
                "company_name": "Northwind Services",
                "email": "PRIYA@example.com",
                "phone": "+91 98765 43210",
                "address": "  Kochi, Kerala  ",
                "country": "in",
            },
        )

        supplier = Supplier.objects.get(email="priya@example.com")
        self.assertRedirects(
            response, reverse("purchasing:detail", kwargs={"supplier_id": supplier.pk})
        )
        self.assertEqual(supplier.tenant, self.tenant)
        self.assertEqual(supplier.name, "Priya Nair")
        self.assertEqual(supplier.address, "Kochi, Kerala")
        self.assertEqual(supplier.country, "IN")
        self.assertEqual(supplier.created_by, self.owner)
        self.assertEqual(supplier.updated_by, self.owner)
        event = AuditEvent.objects.get(entity_id=supplier.pk)
        self.assertEqual(event.action, "supplier.created")
        self.assertEqual(event.correlation_id, response["X-Request-ID"])

    def test_supplier_list_search_is_tenant_scoped(self):
        visible = self.supplier(name="Aster Labs")
        other_tenant = Tenant.objects.create(name="Contoso", slug="contoso")
        hidden = self.supplier(tenant=other_tenant, name="Aster Global")

        response = self.client.get(reverse("purchasing:list"), {"q": "Aster"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, visible.name)
        self.assertNotContains(response, hidden.name)

    def test_forged_supplier_id_from_another_tenant_is_not_found(self):
        other_tenant = Tenant.objects.create(name="Contoso", slug="contoso")
        other_supplier = self.supplier(tenant=other_tenant)

        response = self.client.get(
            reverse("purchasing:detail", kwargs={"supplier_id": other_supplier.pk})
        )

        self.assertEqual(response.status_code, 404)

    def test_supplier_can_be_archived_and_restored_without_deletion(self):
        supplier = self.supplier()
        archive_url = reverse(
            "purchasing:set_status",
            kwargs={"supplier_id": supplier.pk, "status": Supplier.Status.INACTIVE},
        )
        response = self.client.post(archive_url)

        self.assertRedirects(
            response, reverse("purchasing:detail", kwargs={"supplier_id": supplier.pk})
        )
        supplier.refresh_from_db()
        self.assertEqual(supplier.status, Supplier.Status.INACTIVE)
        self.assertTrue(Supplier.objects.filter(pk=supplier.pk).exists())
        self.assertNotContains(
            self.client.get(reverse("purchasing:list")), supplier.name
        )
        self.assertContains(
            self.client.get(reverse("purchasing:list"), {"status": "all"}),
            supplier.name,
        )

        restore_url = reverse(
            "purchasing:set_status",
            kwargs={"supplier_id": supplier.pk, "status": Supplier.Status.ACTIVE},
        )
        self.client.post(restore_url)
        supplier.refresh_from_db()
        self.assertEqual(supplier.status, Supplier.Status.ACTIVE)

    def test_viewer_can_read_but_cannot_create_suppliers(self):
        viewer = get_user_model().objects.create_user(
            "viewer@example.com", password="correct-horse"
        )
        TenantMembership.objects.create(
            tenant=self.tenant, user=viewer, role=TenantMembership.Role.VIEWER
        )
        self.client.logout()
        self.assertTrue(self.client.login(email=viewer.email, password="correct-horse"))

        list_response = self.client.get(reverse("purchasing:list"))
        create_response = self.client.post(
            reverse("purchasing:create"), {"name": "Unauthorized"}
        )

        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(create_response.status_code, 403)
        self.assertFalse(Supplier.objects.filter(name="Unauthorized").exists())

    def test_role_permissions_and_service_revocation(self):
        membership = TenantMembership.objects.get(tenant=self.tenant, user=self.owner)
        for role in ["staff", "viewer"]:
            membership.role = role
            membership.save()
            self.assertEqual(
                self.client.get(reverse("purchasing:create")).status_code, 403
            )
            with self.assertRaises(PermissionDenied):
                create_supplier(tenant=self.tenant, actor=self.owner, values={})
        membership.role = "manager"
        membership.save()
        self.assertEqual(self.client.get(reverse("purchasing:create")).status_code, 200)
        membership.status = "inactive"
        membership.save()
        with self.assertRaises(PermissionDenied):
            create_supplier(tenant=self.tenant, actor=self.owner, values={})

    def test_cross_tenant_updates_and_status_changes_are_denied(self):
        other = Tenant.objects.create(name="Other", slug="other")
        supplier = self.supplier(tenant=other)
        for name, kwargs in [
            ("purchasing:update", {"supplier_id": supplier.pk}),
            (
                "purchasing:set_status",
                {"supplier_id": supplier.pk, "status": "inactive"},
            ),
        ]:
            self.assertEqual(
                self.client.post(
                    reverse(name, kwargs=kwargs), {"name": "Tampered"}
                ).status_code,
                404,
            )
        supplier.refresh_from_db()
        self.assertEqual(supplier.status, "active")
        self.assertNotEqual(supplier.name, "Tampered")

    def test_audit_failure_rolls_back_supplier_creation(self):
        with patch(
            "apps.purchasing.services.record_event",
            side_effect=RuntimeError("audit failed"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse("purchasing:create"), {"name": "Rolled back"})
        self.assertFalse(Supplier.objects.filter(name="Rolled back").exists())

    def test_archiving_requires_post_and_invalid_form_is_rejected(self):
        supplier = self.supplier()
        url = reverse(
            "purchasing:set_status",
            kwargs={"supplier_id": supplier.pk, "status": "inactive"},
        )
        self.assertEqual(self.client.get(url).status_code, 405)
        response = self.client.post(
            reverse("purchasing:create"), {"name": "Bad phone", "phone": "script:12345"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Supplier.objects.filter(name="Bad phone").exists())

    @override_settings(BILLING_ONBOARDING_ENABLED=False)
    def test_deferred_billing_sends_owner_to_workspace(self):
        self.assertRedirects(
            self.client.get(reverse("billing:after_login")), reverse("dashboard:index")
        )
