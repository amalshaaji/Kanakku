from django.test import Client, TestCase
from django.urls import reverse

from apps.dashboard.models import DashboardPreference
from apps.sales.test_workflow import FinancialFixtures
from apps.tenants.middleware import ACTIVE_TENANT_SESSION_KEY
from apps.tenants.models import Tenant, TenantMembership


class CustomDashboardTests(FinancialFixtures, TestCase):
    def test_defaults_and_persisted_selection(self):
        self.issue()
        url = reverse("dashboard:custom")
        response = self.client.get(url)
        self.assertEqual(response.context["sales"]["invoiced"], 118)
        self.assertNotIn("margin", response.context)
        self.assertRedirects(self.client.post(url, {"widgets": ["margin"]}), url)
        response = self.client.get(url)
        self.assertContains(response, "Unavailable")
        self.assertNotIn("sales", response.context)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertRedirects(self.client.post(url, {}), url)
        self.assertContains(self.client.get(url), "Choose the cards you want to see")

    def test_preferences_follow_the_active_business_and_user(self):
        url = reverse("dashboard:custom")
        other = Tenant.objects.create(name="Other business", slug="other")
        TenantMembership.objects.create(tenant=other, user=self.owner, role="viewer")
        self.client.post(url, {"widgets": ["margin"], "tenant": other.pk})
        self.assertEqual(DashboardPreference.objects.get().tenant, self.tenant)
        session = self.client.session
        session[ACTIVE_TENANT_SESSION_KEY] = str(other.pk)
        session.save()
        self.assertEqual(self.client.get(url).context["selected"], ("sales", "stock"))
        self.assertRedirects(self.client.post(url, {"widgets": ["stock"]}), url)
        self.assertEqual(DashboardPreference.objects.count(), 2)

    def test_invalid_choices_anonymous_requests_and_revoked_membership(self):
        url = reverse("dashboard:custom")
        self.assertEqual(Client().get(url).status_code, 302)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.owner)
        self.assertEqual(csrf_client.post(url, {"widgets": ["sales"]}).status_code, 403)
        self.assertEqual(
            self.client.post(url, {"widgets": ["unknown"]}).status_code, 400
        )
        self.membership.status = "inactive"
        self.membership.save(update_fields=["status"])
        self.assertEqual(self.client.post(url, {"widgets": ["sales"]}).status_code, 403)
        self.assertFalse(DashboardPreference.objects.exists())
