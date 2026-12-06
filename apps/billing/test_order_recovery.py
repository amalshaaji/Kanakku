from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings

from apps.audit.models import AuditEvent
from apps.billing.maintenance import run_maintenance
from apps.billing.models import CheckoutOrder, Subscription
from apps.billing.standard import reconcile_order
from apps.billing.tests import CONFIG, BillingFixtures


@override_settings(**CONFIG, RAZORPAY_STANDARD_ENABLED=True)
class OrderRecoveryTests(BillingFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.order = CheckoutOrder.objects.create(
            tenant=self.tenant,
            actor=self.owner,
            plan=self.plan,
            amount=49900,
            mode="test",
            provider_id="order_Recover",
        )
        self.remote_order = {
            "id": self.order.provider_id,
            "receipt": self.order.pk.hex,
            "amount": 49900,
            "currency": "INR",
            "status": "paid",
        }
        self.payment = {
            "id": "pay_Recover",
            "order_id": self.order.provider_id,
            "amount": 49900,
            "currency": "INR",
            "status": "captured",
            "captured": True,
        }

    def configure_sdk(self, sdk):
        sdk.return_value.order.fetch.return_value = self.remote_order
        sdk.return_value.order.payments.return_value = {"items": [self.payment]}

    @patch("apps.billing.standard.client")
    def test_missing_browser_callback_is_recovered_once_without_subscription_access(
        self, sdk
    ):
        self.configure_sdk(sdk)
        for _ in range(2):
            result = reconcile_order(self.order.pk)
        self.assertIsNotNone(result.paid_at)
        self.assertIsNone(result.signature_verified_at)
        self.assertFalse(Subscription.objects.exists())
        self.assertEqual(
            AuditEvent.objects.filter(
                action="billing.order_payment_reconciled"
            ).count(),
            1,
        )

    @patch("apps.billing.standard.client")
    def test_scheduler_recovers_capture_without_user_or_event(self, sdk):
        self.configure_sdk(sdk)
        counts = run_maintenance(1)
        self.assertEqual(counts["orders"], 1)
        self.order.refresh_from_db()
        self.assertIsNotNone(self.order.paid_at)

    @patch("apps.billing.standard.client")
    def test_authorized_payment_does_not_mark_order_paid(self, sdk):
        self.remote_order["status"] = "attempted"
        self.payment.update(status="authorized", captured=False)
        self.configure_sdk(sdk)
        result = reconcile_order(self.order.pk)
        self.assertIsNone(result.paid_at)
        self.assertIsNotNone(result.last_checked_at)

    @patch("apps.billing.standard.client")
    def test_mismatched_order_binding_and_payment_never_mark_paid(self, sdk):
        self.configure_sdk(sdk)
        for key, wrong in (
            ("receipt", "foreign"),
            ("amount", 1),
            ("currency", "USD"),
            ("id", "order_Foreign"),
        ):
            with self.subTest(key=key):
                remote = {**self.remote_order, key: wrong}
                sdk.return_value.order.fetch.return_value = remote
                with self.assertRaises(ValidationError):
                    reconcile_order(self.order.pk)
        sdk.return_value.order.fetch.return_value = self.remote_order
        for key, wrong in (
            ("order_id", "order_Foreign"),
            ("amount", True),
            ("captured", False),
        ):
            with self.subTest(key=key):
                sdk.return_value.order.payments.return_value = {
                    "items": [{**self.payment, key: wrong}]
                }
                with self.assertRaises(ValidationError):
                    reconcile_order(self.order.pk)
        self.order.refresh_from_db()
        self.assertIsNone(self.order.paid_at)

    @patch("apps.billing.standard.client")
    def test_ambiguous_creation_recovery_requires_platform_operator(self, sdk):
        self.order.provider_id = None
        self.order.save()
        with self.assertRaises(PermissionDenied):
            reconcile_order(
                self.order.pk, provider_id="order_Recover", actor=self.owner
            )
        sdk.assert_not_called()

    @patch("apps.billing.standard.client")
    def test_wrong_mode_does_not_contact_provider(self, sdk):
        self.order.mode = "live"
        self.order.save()
        with self.assertRaises(ValidationError):
            reconcile_order(self.order.pk)
        sdk.assert_not_called()

    @patch("apps.billing.standard.client")
    def test_audit_failure_rolls_back_capture(self, sdk):
        self.configure_sdk(sdk)
        with patch("apps.billing.standard.record_event", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                reconcile_order(self.order.pk)
        self.order.refresh_from_db()
        self.assertIsNone(self.order.paid_at)

    @patch("apps.billing.standard.client")
    def test_paid_order_without_captured_payment_requires_review(self, sdk):
        self.configure_sdk(sdk)
        sdk.return_value.order.payments.return_value = {"items": []}
        with self.assertRaises(ValidationError):
            reconcile_order(self.order.pk)
