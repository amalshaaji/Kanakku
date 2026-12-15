from django.test import TestCase
from django.urls import reverse

from apps.sales.test_workflow import FinancialFixtures


class TimelineTests(FinancialFixtures, TestCase):
    def test_timeline_combines_sources_and_outstanding_balance(self):
        invoice = self.issue(self.draft())
        self.pay(invoice, amount="10.00")
        url = reverse("customers:timeline", args=[invoice.customer_id])
        self.assertRedirects(self.client.post(url, {"body": "Call next week"}), url)
        response = self.client.get(url)
        self.assertContains(response, "Call next week")
        self.assertContains(response, reverse("sales:detail", args=[invoice.pk]))
        self.assertEqual(
            {event["event_kind"] for event in response.context["page_obj"]},
            {"invoice", "payment", "note"},
        )
        self.assertEqual(response.context["outstanding"], invoice.total - 10)
        self.membership.role = "viewer"
        self.membership.save(update_fields=["role"])
        self.assertEqual(self.client.post(url, {"body": "Denied"}).status_code, 403)

    def test_due_follow_up_can_be_completed_once(self):
        from apps.audit.models import AuditEvent
        from apps.customers.models import CustomerNote

        url = reverse("customers:timeline", args=[self.customer.pk])
        self.assertRedirects(
            self.client.post(
                url,
                {
                    "body": "Call about invoice",
                    "due_on": self.today.isoformat(),
                    "assigned_to": self.owner.pk,
                },
            ),
            url,
        )
        note = CustomerNote.objects.get()
        due = reverse("customers:follow_ups")
        self.assertContains(self.client.get(due), "Call about invoice")
        finish = reverse("customers:complete_follow_up", args=[note.pk])
        self.assertEqual(self.client.get(finish).status_code, 405)
        self.assertRedirects(self.client.post(finish), url)
        self.assertRedirects(self.client.post(finish), url)
        self.assertNotContains(self.client.get(due), "Call about invoice")
        self.assertContains(self.client.get(url), "Done")
        self.assertEqual(
            AuditEvent.objects.filter(action="customer.follow_up_completed").count(), 1
        )
