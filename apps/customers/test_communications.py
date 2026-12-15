from django.test import TestCase
from django.urls import reverse

from apps.customers.models import CommunicationConsent, Customer
from apps.sales.test_workflow import FinancialFixtures
from apps.tenants.models import Tenant


class CommunicationConsentTests(FinancialFixtures, TestCase):
    def test_records_consent_for_the_contact_and_purpose(self):
        url = reverse("customers:communications", args=[self.customer.pk])
        payload = {
            "channel": "email",
            "purpose": "service",
            "decision": "granted",
            "source": "Confirmed by customer",
        }
        self.assertContains(self.client.get(url), "No consent recorded")
        self.assertContains(self.client.post(url, payload), "before recording opt-in")
        self.customer.email = "billing@example.com"
        self.customer.save(update_fields=["email"])
        self.assertRedirects(self.client.post(url, payload), url)
        self.assertTrue(
            CommunicationConsent.latest_for(self.customer).get().allows(self.customer)
        )
        self.customer.email = "new@example.com"
        self.customer.save(update_fields=["email"])
        self.assertContains(self.client.get(url), "Contact changed")

        self.assertRedirects(
            self.client.post(url, {**payload, "decision": "withdrawn"}), url
        )
        latest = CommunicationConsent.latest_for(self.customer).get()
        self.assertFalse(latest.allows(self.customer))
        self.assertEqual(latest.decision, "withdrawn")
        self.assertEqual(self.customer.communication_consents.count(), 2)

    def test_preferences_are_workspace_scoped(self):
        tenant = Tenant.objects.create(name="Other workspace", slug="other")
        customer = Customer.objects.create(
            tenant=tenant, name="Private customer", created_by=self.owner
        )
        url = reverse("customers:communications", args=[customer.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {}).status_code, 404)
