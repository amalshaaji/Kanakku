from unittest.mock import patch

from django.test import Client, TestCase
from django.urls import reverse

from apps.customers.models import CommunicationConsent, CustomerQuote, WhatsAppDelivery
from apps.sales.test_workflow import FinancialFixtures


class WhatsAppTests(FinancialFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.customer.phone = "+919876543210"
        self.customer.save(update_fields=["phone"])
        enabled = patch("apps.customers.whatsapp.provider.enabled", return_value=True)
        template = patch(
            "apps.customers.whatsapp.provider.template_for", return_value="HX-template"
        )
        self.addCleanup(enabled.stop)
        self.addCleanup(template.stop)
        enabled.start()
        template.start()

    def consent(self, purpose="service"):
        return CommunicationConsent.objects.create(
            customer=self.customer,
            channel="whatsapp",
            purpose=purpose,
            decision="granted",
            destination=self.customer.phone,
            source="Customer request",
            recorded_by=self.owner,
        )

    def test_quote_delivery_status_and_public_opt_out(self):
        quote = CustomerQuote.objects.create(
            customer=self.customer,
            title="Parts",
            scope="Replacement parts",
            total="100",
            currency="INR",
            valid_until=self.today,
            created_by=self.owner,
        )
        url = reverse("customers:quote_whatsapp", args=[quote.pk])
        self.consent(purpose="marketing")
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.client.post(url)
        self.assertEqual(callbacks, [])
        self.consent()
        with patch(
            "apps.customers.whatsapp.provider.submit",
            return_value=("SM-id", "submitted"),
        ) as submit:
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(url)
                self.client.post(url)
        submit.assert_called_once()
        kind, number, variables = submit.call_args.args
        self.assertEqual((kind, number), ("quote", self.customer.phone))
        self.assertEqual(variables["3"], "INR 100.00")
        token = variables["5"]
        delivery = WhatsAppDelivery.objects.get()
        refresh = reverse("customers:whatsapp_refresh", args=[delivery.pk])
        with patch(
            "apps.customers.whatsapp.provider.fetch_status", return_value="delivered"
        ):
            self.client.post(refresh)
        timeline = reverse("customers:timeline", args=[self.customer.pk])
        self.assertContains(self.client.get(timeline), "Delivered")
        public = Client(enforce_csrf_checks=True)
        quote_page = reverse("customers:whatsapp_message", args=[token])
        self.assertContains(public.get(quote_page), quote.scope)
        opt_out = reverse("customers:whatsapp_opt_out", args=[token])
        self.assertEqual(public.get(opt_out).status_code, 405)
        self.assertEqual(public.post(opt_out).status_code, 403)
        csrf = public.cookies["csrftoken"].value
        self.assertEqual(
            public.post(opt_out, {"csrfmiddlewaretoken": csrf}).status_code, 200
        )
        self.assertEqual(
            self.customer.communication_consents.latest("pk").decision, "withdrawn"
        )
        self.assertEqual(
            self.customer.communication_consents.get(purpose="marketing").decision,
            "granted",
        )

        invoice = self.issue()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.client.post(
                reverse("customers:invoice_reminder_whatsapp", args=[invoice.pk])
            )
        self.assertEqual(callbacks, [])
        self.assertEqual(WhatsAppDelivery.objects.count(), 1)

    def test_reminder_rechecks_contact_after_reserving_delivery(self):
        self.consent()
        invoice = self.issue()
        url = reverse("customers:invoice_reminder_whatsapp", args=[invoice.pk])
        with self.captureOnCommitCallbacks() as callbacks:
            self.client.post(url)
        self.customer.phone = "+919876543211"
        self.customer.save(update_fields=["phone"])
        with patch("apps.customers.whatsapp.provider.submit") as submit:
            callbacks[0]()
        submit.assert_not_called()
        self.assertEqual(WhatsAppDelivery.objects.get().status, "skipped")

    def test_operator_send_uses_only_the_configured_test_number(self):
        url = reverse("customers:whatsapp_test")
        self.assertEqual(self.client.post(url).status_code, 403)
        self.owner.is_staff = True
        self.owner.save(update_fields=["is_staff"])
        with patch.dict("os.environ", {"TWILIO_WHATSAPP_TEST_TO": "+14155550100"}):
            with patch("apps.customers.whatsapp.cache.add", return_value=True):
                with patch(
                    "apps.customers.whatsapp.provider.submit",
                    return_value=("SM-id", "submitted"),
                ) as submit:
                    self.client.post(url, {"destination": self.customer.phone})
        submit.assert_called_once_with("test", "+14155550100")
        self.assertFalse(WhatsAppDelivery.objects.exists())
