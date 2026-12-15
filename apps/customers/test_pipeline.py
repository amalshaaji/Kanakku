from django.test import TestCase
from django.urls import reverse

from apps.customers.models import Customer, CustomerQuote, SalesLead
from apps.sales.test_workflow import FinancialFixtures
from apps.tenants.models import Tenant


class LeadPipelineTests(FinancialFixtures, TestCase):
    def test_assigns_lead_and_enforces_stage_progression(self):
        listing = reverse("customers:pipeline")
        payload = {
            "name": "Demo prospect",
            "assigned_to": str(self.owner.pk),
            "follow_up_on": self.today.isoformat(),
        }
        self.assertRedirects(
            self.client.post(
                reverse("customers:lead_create"), {**payload, "stage": "won"}
            ),
            listing,
        )
        lead = SalesLead.objects.get()
        self.assertEqual(lead.stage, "new")
        self.assertEqual(lead.assigned_to, self.owner)
        self.assertEqual(lead.follow_up_on, self.today)
        edit = reverse("customers:lead_edit", args=[lead.pk])
        self.assertContains(
            self.client.post(edit, {**payload, "stage": "won"}), "valid choice"
        )
        for stage in ("qualified", "quoted", "won"):
            self.assertRedirects(
                self.client.post(edit, {**payload, "stage": stage}), listing
            )
            lead.refresh_from_db()
            self.assertEqual(lead.stage, stage)
        self.assertContains(self.client.get(listing, {"stage": "won"}), lead.name)
        self.assertNotContains(self.client.get(listing, {"stage": "new"}), lead.name)

    def test_other_workspaces_cannot_read_or_edit_leads(self):
        tenant = Tenant.objects.create(name="Other workspace", slug="other")
        lead = SalesLead.objects.create(tenant=tenant, name="Private prospect")
        self.assertNotContains(
            self.client.get(reverse("customers:pipeline")), lead.name
        )
        edit = reverse("customers:lead_edit", args=[lead.pk])
        self.assertEqual(self.client.get(edit).status_code, 404)
        self.assertEqual(self.client.post(edit, {"name": "Changed"}).status_code, 404)

    def test_deal_links_only_quotes_for_its_customer(self):
        other_customer = Customer.objects.create(
            tenant=self.tenant, name="Other customer", created_by=self.owner
        )
        lead = SalesLead.objects.create(
            tenant=self.tenant, name="Service deal", customer=self.customer
        )
        quote, other_quote = [
            CustomerQuote.objects.create(
                customer=customer,
                title="Consulting",
                total="100.00",
                currency="INR",
                valid_until=self.today,
                created_by=self.owner,
            )
            for customer in (self.customer, other_customer)
        ]
        link = reverse("customers:deal_quote_link", args=[lead.pk])
        self.client.post(link, {"quote": other_quote.pk})
        lead.refresh_from_db()
        self.assertIsNone(lead.quote_id)
        self.client.post(link, {"quote": quote.pk})
        lead.refresh_from_db()
        self.assertEqual(lead.quote_id, quote.pk)
        self.client.post(
            reverse("customers:lead_edit", args=[lead.pk]),
            {"name": lead.name, "stage": lead.stage, "customer": other_customer.pk},
        )
        lead.refresh_from_db()
        self.assertEqual(lead.customer_id, self.customer.pk)

    def test_creating_quote_from_deal_links_once(self):
        lead = SalesLead.objects.create(
            tenant=self.tenant, name="Service deal", customer=self.customer
        )
        create = reverse("customers:deal_quote_create", args=[lead.pk])
        payload = {
            "title": "Consulting",
            "scope": "One visit",
            "total": "100",
            "valid_until": self.today,
        }
        response = self.client.post(create, payload)
        lead.refresh_from_db()
        self.assertEqual(lead.quote.customer_id, self.customer.pk)
        detail = reverse("customers:quote_detail", args=[lead.quote_id])
        self.assertRedirects(response, detail)
        self.assertRedirects(self.client.post(create, payload), detail)
        self.assertEqual(
            CustomerQuote.objects.filter(customer=self.customer).count(), 1
        )
