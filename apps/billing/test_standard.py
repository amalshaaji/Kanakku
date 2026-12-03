import hashlib
import hmac
import json
import uuid
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.billing.models import CheckoutOrder, PlanSelection, Subscription
from apps.billing.standard import ProviderAuthError
from apps.billing.tests import CONFIG, BillingFixtures


@override_settings(**CONFIG, RAZORPAY_STANDARD_ENABLED=True)
class StandardCheckoutTests(BillingFixtures, TestCase):
    def setUp(self):
        super().setUp()
        PlanSelection.objects.create(
            tenant=self.tenant, plan=self.plan, selected_by=self.owner
        )
        self.attempt = str(uuid.uuid4())

    def post(self, name, data, client=None):
        return (client or self.client).post(
            reverse(name), json.dumps(data), content_type="application/json"
        )

    def order(self):
        return CheckoutOrder.objects.create(
            tenant=self.tenant,
            actor=self.owner,
            plan=self.plan,
            amount=49900,
            mode="test",
            provider_id="order_Synthetic",
        )

    def verification(self, order, payment="pay_Synthetic"):
        signature = hmac.new(
            settings.RAZORPAY_KEY_SECRET.encode(),
            f"{order.provider_id}|{payment}".encode(),
            hashlib.sha256,
        ).hexdigest()
        return {
            "razorpay_order_id": order.provider_id,
            "razorpay_payment_id": payment,
            "razorpay_signature": signature,
        }

    @patch("apps.billing.standard.client")
    def test_create_order_server_price_and_idempotent_retry(self, sdk):
        def remote(data):
            self.assertEqual(data["amount"], 49900)
            self.assertEqual(data["currency"], "INR")
            return {"id": "order_Synthetic", **data}

        sdk.return_value.order.create.side_effect = remote
        for _ in range(2):
            response = self.post("create-order", {"attempt_id": self.attempt})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.json(),
                {"order_id": "order_Synthetic", "amount": 49900, "currency": "INR"},
            )
        self.assertEqual(sdk.return_value.order.create.call_count, 1)
        self.assertFalse(Subscription.objects.exists())

    @patch("apps.billing.standard.client")
    def test_invalid_prices_currency_and_missing_fields(self, sdk):
        for data in [
            {},
            [],
            {"attempt_id": "x"},
            {"attempt_id": self.attempt, "amount": 99},
            {"attempt_id": self.attempt, "amount": True},
            {"attempt_id": self.attempt, "currency": "USD"},
        ]:
            self.assertEqual(self.post("create-order", data).status_code, 400)
        self.plan.amount_paise = 99
        self.plan.save()
        self.assertEqual(
            self.post("create-order", {"attempt_id": self.attempt}).status_code, 400
        )
        sdk.assert_not_called()

    @patch("apps.billing.standard.client")
    def test_authentication_and_api_errors_are_sanitized_and_not_retried(self, sdk):
        for exc, status in [
            (ProviderAuthError(), 401),
            (RuntimeError("sensitive provider data"), 500),
            (ValueError("invalid provider JSON"), 500),
        ]:
            attempt = str(uuid.uuid4())
            sdk.return_value.order.create.side_effect = exc
            response = self.post("create-order", {"attempt_id": attempt})
            self.assertEqual(response.status_code, status)
            self.assertNotIn("sensitive", response.content.decode())
            sdk.reset_mock()
            self.assertEqual(
                self.post("create-order", {"attempt_id": attempt}).status_code, 409
            )
            sdk.assert_not_called()

    @patch("apps.billing.standard.client")
    def test_captured_payment_and_replay_are_idempotent_without_subscription(self, sdk):
        order = self.order()
        sdk.return_value.payment.fetch.return_value = {
            "id": "pay_Synthetic",
            "order_id": order.provider_id,
            "amount": 49900,
            "currency": "INR",
            "status": "captured",
            "captured": True,
        }
        for _ in range(2):
            response = self.post("verify-payment", self.verification(order))
            self.assertEqual(response.json(), {"success": True, "paid": True})
        self.assertEqual(sdk.return_value.payment.fetch.call_count, 1)
        order.refresh_from_db()
        self.assertIsNotNone(order.paid_at)
        self.assertFalse(Subscription.objects.exists())

    @patch("apps.billing.standard.client")
    def test_authorized_payment_not_paid_until_captured(self, sdk):
        order = self.order()
        payment = {
            "id": "pay_Synthetic",
            "order_id": order.provider_id,
            "amount": 49900,
            "currency": "INR",
            "status": "authorized",
            "captured": False,
        }
        sdk.return_value.payment.fetch.return_value = payment
        self.assertEqual(
            self.post("verify-payment", self.verification(order)).json(),
            {"success": True, "paid": False},
        )
        order.refresh_from_db()
        self.assertIsNone(order.paid_at)
        payment.update(status="captured", captured=True)
        self.assertTrue(
            self.post("verify-payment", self.verification(order)).json()["paid"]
        )

    @patch("apps.billing.standard.client")
    def test_bad_signature_missing_fields_and_foreign_order_never_verify(self, sdk):
        order = self.order()
        bad = self.verification(order)
        bad["razorpay_signature"] = "0" * 64
        for data in [{}, bad, {**bad, "razorpay_order_id": "order_Foreign"}]:
            self.assertEqual(self.post("verify-payment", data).status_code, 400)
        sdk.assert_not_called()
        order.refresh_from_db()
        self.assertIsNone(order.signature_verified_at)
        self.assertIsNone(order.paid_at)

    @patch("apps.billing.standard.client")
    def test_remote_payment_mismatch_never_marks_paid(self, sdk):
        order = self.order()
        sdk.return_value.payment.fetch.return_value = {
            "id": "pay_Synthetic",
            "order_id": "order_Foreign",
            "amount": 49900,
            "currency": "INR",
            "status": "captured",
            "captured": True,
        }
        self.assertEqual(
            self.post("verify-payment", self.verification(order)).status_code, 400
        )
        order.refresh_from_db()
        self.assertIsNone(order.paid_at)

    def test_access_csrf_and_post_only(self):
        anonymous = Client()
        self.assertEqual(self.post("create-order", {}, anonymous).status_code, 401)
        self.assertEqual(self.client.get(reverse("create-order")).status_code, 405)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.owner)
        self.assertEqual(self.post("create-order", {}, csrf).status_code, 403)
        self.membership.role = "admin"
        self.membership.save()
        for name in ["create-order", "verify-payment"]:
            self.assertEqual(self.post(name, {}).status_code, 403)

    def test_page_exposes_only_public_key_and_disabled_configuration(self):
        response = self.client.get(reverse("billing:standard"))
        self.assertContains(response, settings.RAZORPAY_KEY_ID)
        self.assertNotContains(response, settings.RAZORPAY_KEY_SECRET)
        self.assertContains(response, "checkout.razorpay.com/v1/checkout.js")
        with override_settings(RAZORPAY_STANDARD_ENABLED=False):
            self.assertEqual(self.post("create-order", {}).status_code, 503)

    @patch("apps.billing.standard.client")
    def test_wrong_mode_order_cannot_be_verified(self, sdk):
        order = self.order()
        order.mode = "live"
        order.save()
        self.assertEqual(
            self.post("verify-payment", self.verification(order)).status_code, 400
        )
        sdk.assert_not_called()

    @patch("apps.billing.standard.client")
    def test_foreign_order_is_not_accessible(self, sdk):
        order = self.order()
        order.actor = get_user_model().objects.create_user("other-payer@example.test")
        order.save()
        self.assertEqual(
            self.post("create-order", {"attempt_id": str(order.pk)}).status_code, 404
        )
        self.assertEqual(
            self.post("verify-payment", self.verification(order)).status_code, 400
        )
        sdk.assert_not_called()

    @patch(
        "apps.billing.standard.record_event", side_effect=RuntimeError("audit failed")
    )
    @patch("apps.billing.standard.client")
    def test_audit_failure_rolls_back_payment_record(self, sdk, audit):
        order = self.order()
        sdk.return_value.payment.fetch.return_value = {
            "id": "pay_Synthetic",
            "order_id": order.provider_id,
            "amount": 49900,
            "currency": "INR",
            "status": "captured",
            "captured": True,
        }
        self.assertEqual(
            self.post("verify-payment", self.verification(order)).status_code, 500
        )
        order.refresh_from_db()
        self.assertIsNone(order.paid_at)
        self.assertIsNone(order.signature_verified_at)
