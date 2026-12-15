from unittest.mock import patch
from urllib.parse import urlsplit

from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.customers.models import (
    CommunicationConsent,
    CustomerEmailDelivery,
    EmailCampaign,
)
from apps.sales.test_workflow import FinancialFixtures


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class CampaignTests(FinancialFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.customer.email = "recipient@example.com"
        self.customer.save(update_fields=["email"])
        self.campaign = EmailCampaign.objects.create(
            tenant=self.tenant, subject="December offers", body="Read our latest offer."
        )

    def url(self, action):
        return reverse(f"customers:campaign_{action}", args=[self.campaign.pk])

    def consent(self, decision="granted", purpose="marketing"):
        return CommunicationConsent.objects.create(
            customer=self.customer,
            channel="email",
            purpose=purpose,
            decision=decision,
            source="Confirmed by customer",
            recorded_by=self.owner,
            destination=self.customer.email,
        )

    def test_preview_test_send_and_delivery_history(self):
        self.consent(purpose="service")
        self.assertNotContains(self.client.get(self.url("detail")), self.customer.email)
        self.consent()
        self.assertContains(self.client.get(self.url("detail")), self.customer.email)
        self.client.post(self.url("test"), {"recipient": self.customer.email})
        self.assertEqual(mail.outbox[0].to, [self.owner.email])
        self.assertFalse(CustomerEmailDelivery.objects.exists())

        self.client.post(self.url("send"))
        self.client.post(self.url("send"))
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[1].to, [self.customer.email])
        path = urlsplit(mail.outbox[1].body.split()[-1]).path
        public = Client(enforce_csrf_checks=True)
        self.assertEqual(public.get(path).status_code, 200)
        self.assertEqual(public.post(path).status_code, 403)
        self.assertEqual(self.customer.communication_consents.count(), 2)
        token = public.cookies["csrftoken"].value
        self.assertEqual(
            public.post(path, {"csrfmiddlewaretoken": token}).status_code, 200
        )
        public.post(path, {"csrfmiddlewaretoken": token})
        self.assertEqual(self.customer.communication_consents.count(), 3)
        self.assertEqual(
            self.customer.communication_consents.latest("pk").decision, "withdrawn"
        )
        self.assertEqual(
            self.customer.communication_consents.get(purpose="service").decision,
            "granted",
        )
        timeline = reverse("customers:timeline", args=[self.customer.pk])
        self.assertContains(self.client.get(timeline), self.campaign.subject)

    def test_rechecks_consent_after_queuing(self):
        self.consent()
        with patch("apps.customers.campaigns.claim_delivery", return_value=None):
            self.client.post(self.url("send"))
        self.assertEqual(CustomerEmailDelivery.objects.get().status, "queued")
        self.consent(decision="withdrawn")
        self.client.post(self.url("send"))
        self.assertEqual(CustomerEmailDelivery.objects.get().status, "skipped")
        self.assertFalse(getattr(mail, "outbox", []))
