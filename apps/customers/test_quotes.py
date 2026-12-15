import uuid

from django.test import TestCase
from django.urls import reverse

from apps.customers.models import CustomerQuote, SalesLead
from apps.sales.test_workflow import FinancialFixtures


class CustomerQuoteTests(FinancialFixtures, TestCase):
    def test_quote_appears_in_timeline_and_records_acceptance(self):
        customer = self.customer
        create = reverse("customers:quote_create", args=[customer.pk])
        self.client.post(
            create,
            {
                "title": "Annual maintenance",
                "scope": "Four service visits",
                "total": "6000.00",
                "valid_until": self.today.isoformat(),
            },
        )
        quote = CustomerQuote.objects.get(customer=customer)
        detail = reverse("customers:quote_detail", args=[quote.pk])
        decision = reverse("customers:quote_decision", args=[quote.pk])
        timeline = reverse("customers:timeline", args=[customer.pk])
        self.assertContains(self.client.get(timeline), detail)
        self.assertContains(self.client.get(detail), "Four service visits")
        self.assertRedirects(self.client.post(decision, {"status": "accepted"}), detail)
        quote.refresh_from_db()
        self.assertEqual(quote.status, "accepted")
        self.client.post(decision, {"status": "declined"})
        quote.refresh_from_db()
        self.assertEqual(quote.status, "accepted")

    def test_calculates_line_total_on_server(self):
        create = reverse("customers:quote_create", args=[self.customer.pk])
        response = self.client.post(
            create,
            {
                "title": "Replacement parts",
                "scope": "Delivered to site",
                "total": "1",
                "valid_until": self.today.isoformat(),
                "lines-TOTAL_FORMS": "1",
                "lines-INITIAL_FORMS": "0",
                "lines-0-description": "Fastener",
                "lines-0-quantity": "3",
                "lines-0-unit_price": "10.125",
            },
        )
        quote = CustomerQuote.objects.get(customer=self.customer)
        self.assertRedirects(
            response, reverse("customers:quote_detail", args=[quote.pk])
        )
        self.assertEqual(str(quote.total), "30.38")
        self.assertEqual(str(quote.lines.get().total), "30.38")

    def test_converts_accepted_quote_to_one_draft(self):
        quote = CustomerQuote.objects.create(
            customer=self.customer,
            title="Replacement parts",
            total="354.00",
            currency="INR",
            created_by=self.owner,
            valid_until=self.today,
        )
        quote.lines.create(
            description="Fastener", quantity=3, unit_price="118", total="354"
        )
        url = f"{reverse('sales:create')}?quote={quote.pk}"
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.post(
            reverse("customers:quote_decision", args=[quote.pk]), {"status": "accepted"}
        )
        response = self.client.get(url)
        self.assertEqual(response.context["line_forms"].forms[0].initial["quantity"], 3)
        self.assertContains(response, "Fastener")
        payload = {
            "key": str(uuid.uuid4()),
            "customer": str(self.customer.pk),
            "issue_date": self.today.isoformat(),
            "due_date": self.today.isoformat(),
            "buyer_state": "27",
            "place_of_supply": "27",
            "supply_type": "intra_state",
            "delivery_address": self.customer.billing_address,
            "supported_supply": "on",
            "lines-TOTAL_FORMS": "1",
            "lines-INITIAL_FORMS": "1",
            "lines-0-item": str(self.item.pk),
            "lines-0-description": "Fastener",
            "lines-0-quantity": "3",
            "lines-0-unit_price": "100",
            "lines-0-discount": "0",
        }
        response = self.client.post(url, payload)
        quote.refresh_from_db()
        invoice = quote.converted_invoice
        self.assertIsNotNone(invoice)
        self.assertEqual(invoice.state, "draft")
        self.assertEqual(invoice.customer, self.customer)
        self.assertEqual(invoice.lines.get().quantity, 3)
        detail = reverse("sales:detail", args=[invoice.pk])
        lead = SalesLead.objects.create(
            tenant=self.tenant, name="Parts deal", customer=self.customer, quote=quote
        )
        lead_page = self.client.get(reverse("customers:lead_edit", args=[lead.pk]))
        self.assertContains(lead_page, "Open draft invoice")
        self.assertContains(lead_page, detail)
        self.assertRedirects(response, detail)
        payload["key"] = str(uuid.uuid4())
        self.assertRedirects(self.client.post(url, payload), detail)
        self.assertEqual(self.tenant.invoices.count(), 1)
