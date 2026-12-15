from smtplib import SMTPException
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.customers.models import (
    CommunicationConsent,
    CustomerEmailDelivery,
    CustomerQuote,
)
from apps.sales.test_workflow import FinancialFixtures


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class CustomerEmailTests(FinancialFixtures, TestCase):
    def consent(self, *, decision="granted", purpose="service"):
        self.customer.email = "billing@example.com"
        self.customer.save(update_fields=["email"])
        CommunicationConsent.objects.create(
            customer=self.customer,
            channel="email",
            purpose=purpose,
            decision=decision,
            destination=self.customer.email,
            source="Customer request",
            recorded_by=self.owner,
        )

    def test_quote_requires_service_consent_and_sends_once_per_day(self):
        quote = CustomerQuote.objects.create(
            customer=self.customer,
            title="Maintenance",
            scope="Four visits",
            total="472.00",
            currency="INR",
            valid_until=self.today,
            created_by=self.owner,
        )
        url = reverse("customers:quote_send", args=[quote.pk])
        self.consent(purpose="marketing")
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.client.post(url)
        self.assertEqual(callbacks, [])
        self.assertFalse(CustomerEmailDelivery.objects.exists())
        self.consent()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(url)
            self.client.post(url)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Four visits", mail.outbox[0].body)
        self.assertEqual(CustomerEmailDelivery.objects.get().status, "sent")
        timeline = self.client.get(
            reverse("customers:timeline", args=[self.customer.pk])
        )
        self.assertContains(timeline, "Email delivery history")
        self.assertContains(timeline, "billing@example.com")
        self.assertContains(timeline, "Sent")

    def test_reminder_requires_issued_invoice_and_records_failure(self):
        self.consent()
        invoice = self.draft()
        url = reverse("customers:invoice_reminder_send", args=[invoice.pk])
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.client.post(url)
        self.assertEqual(callbacks, [])
        self.issue(invoice)
        with patch("apps.customers.delivery.send_mail", side_effect=SMTPException):
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(url)
        self.assertEqual(CustomerEmailDelivery.objects.get().status, "failed")

    def test_opt_out_blocks_a_reminder(self):
        self.consent()
        self.consent(decision="withdrawn")
        invoice = self.issue()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.client.post(
                reverse("customers:invoice_reminder_send", args=[invoice.pk])
            )
        self.assertEqual(callbacks, [])
        self.assertFalse(CustomerEmailDelivery.objects.exists())
