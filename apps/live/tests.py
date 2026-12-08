from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.live.models import RecordPresence
from apps.sales.test_workflow import FinancialFixtures
from apps.tenants.models import Tenant, TenantMembership


class RecordPresenceNameTests(FinancialFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.invoice = self.draft()
        self.peer = get_user_model().objects.create_user(
            "peer@example.test", full_name="Taylor Example"
        )
        TenantMembership.objects.create(
            tenant=self.tenant, user=self.peer, role="manager"
        )
        self.records = (
            ("invoice", self.invoice.pk, "sales:update"),
            ("customer", self.customer.pk, "customers:update"),
        )

    def test_edit_forms_use_full_names_without_exposing_other_tenants(self):
        other_tenant = Tenant.objects.create(name="Other", slug="presence-other")
        outsider = get_user_model().objects.create_user(
            "outsider@example.test", full_name="Private Outsider"
        )
        for kind, record_id, route in self.records:
            with self.subTest(kind=kind):
                for tenant, user in (
                    (self.tenant, self.peer),
                    (other_tenant, outsider),
                ):
                    RecordPresence.objects.create(
                        tenant=tenant,
                        user=user,
                        object_type=kind,
                        object_id=str(record_id),
                        editing=True,
                    )
                response = self.client.get(reverse(route, args=[record_id]))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["other_editors"], ["Taylor Example"])
                self.assertNotContains(response, "Private Outsider")

    def test_presence_returns_full_names_and_falls_back_to_email(self):
        viewer = get_user_model().objects.create_user("helper@example.test")
        TenantMembership.objects.create(tenant=self.tenant, user=viewer, role="viewer")
        for kind, record_id, _ in self.records:
            with self.subTest(kind=kind):
                for user, editing in ((self.peer, True), (viewer, False)):
                    RecordPresence.objects.create(
                        tenant=self.tenant,
                        user=user,
                        object_type=kind,
                        object_id=str(record_id),
                        editing=editing,
                    )
                response = self.client.post(
                    reverse("live:presence"),
                    {"object_type": kind, "object_id": str(record_id), "viewing": "1"},
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["editors"], ["Taylor Example"])
                self.assertEqual(response.json()["viewers"], ["helper"])
