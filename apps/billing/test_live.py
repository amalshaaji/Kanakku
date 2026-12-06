import hashlib
import hmac
import importlib
import io
import json
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from allauth.account.models import EmailAddress
from allauth.mfa.totp.internal.auth import TOTP
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.http import Http404
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.billing.checks import billing_configuration
from apps.billing.live import LIVE_PLAN_CODES, live_billing_readiness
from apps.billing.models import (
    BillingEvent,
    BillingMaintenance,
    BillingPlan,
    CheckoutOrder,
    Subscription,
)
from apps.billing.plans import provision_plan, publish_plan
from apps.billing.provider import BillingUnavailable
from apps.billing.services import accept_webhook, select_plan, start_checkout
from apps.billing.tests import CONFIG, BillingFixtures

LIVE_CONFIG = {
    **CONFIG,
    "RAZORPAY_MODE": "live",
    "RAZORPAY_KEY_ID": "rzp_live_synthetic",
    "RAZORPAY_WEBHOOK_SECRETS": ["synthetic-live-webhook"],
    "RAZORPAY_STANDARD_ENABLED": True,
}


@override_settings(**LIVE_CONFIG)
class LiveBillingTests(BillingFixtures, TestCase):
    def setUp(self):
        super().setUp()
        seed = importlib.import_module(
            "apps.billing.migrations.0011_approved_live_plans"
        )
        seed.approved_live_plans(apps, SimpleNamespace(connection=connection))
        self.basic = BillingPlan.objects.get(code=LIVE_PLAN_CODES[0])
        self.pro = BillingPlan.objects.get(code=LIVE_PLAN_CODES[1])

    def publish_local_plans(self):
        for plan, provider in (
            (self.basic, "plan_LiveBasic"),
            (self.pro, "plan_LivePro"),
        ):
            plan.razorpay_plan_id = provider
            plan.published = True
            plan.save()

    def healthy_maintenance(self):
        now = timezone.now()
        BillingMaintenance.objects.create(
            mode="live", started_at=now, finished_at=now, succeeded_at=now
        )

    def provider_plan(self, method, path):
        self.assertEqual(method, "GET")
        plan = BillingPlan.objects.get(razorpay_plan_id=path.split("/")[1])
        return {
            "id": plan.razorpay_plan_id,
            "entity": "plan",
            "period": "monthly",
            "interval": 1,
            "item": {"amount": plan.amount_paise, "currency": "INR"},
            "notes": {"app_plan": str(plan.pk)},
        }

    def test_live_catalogue_is_unpublished_and_seed_preserves_bindings(self):
        self.assertEqual(
            (self.basic.amount_paise, self.basic.internal_user_limit), (29900, 3)
        )
        self.assertTrue(self.basic.owner_admin_only)
        self.assertEqual(
            (self.pro.amount_paise, self.pro.internal_user_limit), (49900, 10)
        )
        self.assertFalse(self.pro.owner_admin_only)
        for plan in (self.basic, self.pro):
            self.assertEqual((plan.mode, plan.billing_cycles), ("live", 12))
            self.assertFalse(plan.published)
            self.assertTrue(plan.visible)
            self.assertIsNone(plan.razorpay_plan_id)
            self.assertIsNone(plan.monthly_invoice_limit)
        self.publish_local_plans()
        seed = importlib.import_module(
            "apps.billing.migrations.0011_approved_live_plans"
        )
        for _ in range(2):
            seed.approved_live_plans(apps, SimpleNamespace(connection=connection))
        self.basic.refresh_from_db()
        self.assertTrue(self.basic.published)
        self.assertEqual(self.basic.razorpay_plan_id, "plan_LiveBasic")
        self.assertEqual(
            BillingPlan.objects.filter(code__in=LIVE_PLAN_CODES).count(), 2
        )
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.mode, "test")

    def test_live_choice_does_not_offer_test_plans_or_unpublished_payments(self):
        response = self.client.get(reverse("billing:choose"))
        self.assertEqual({plan.mode for plan in response.context["plans"]}, {"live"})
        self.assertNotContains(response, "Test billing")
        select_plan(tenant=self.tenant, actor=self.owner, plan_code=self.basic.code)
        response = self.client.get(reverse("billing:review"))
        self.assertFalse(response.context["can_checkout"])
        self.assertFalse(response.context["standard_available"])
        with patch("apps.billing.services.api") as provider:
            with self.assertRaises(Http404):
                start_checkout(
                    tenant=self.tenant, actor=self.owner, plan_code=self.basic.code
                )
            provider.assert_not_called()

    def test_unpublished_live_plan_cannot_create_a_one_time_charge(self):
        select_plan(tenant=self.tenant, actor=self.owner, plan_code=self.basic.code)
        with patch("apps.billing.standard.client") as sdk:
            response = self.client.get(reverse("billing:standard"))
            self.assertEqual(response.status_code, 400)
            response = self.client.post(
                reverse("create-order"),
                json.dumps({"attempt_id": str(uuid.uuid4())}),
                content_type="application/json",
            )
            self.assertEqual(response.status_code, 400)
            sdk.assert_not_called()
        self.assertFalse(CheckoutOrder.objects.exists())

    def test_published_live_one_time_order_uses_live_plan_amount_once(self):
        self.publish_local_plans()
        select_plan(tenant=self.tenant, actor=self.owner, plan_code=self.basic.code)
        with patch("apps.billing.standard.client") as sdk:
            sdk.return_value.order.create.side_effect = lambda data: {
                "id": "order_LiveSynthetic",
                **data,
            }
            attempt = str(uuid.uuid4())
            for _ in range(2):
                response = self.client.post(
                    reverse("create-order"),
                    json.dumps({"attempt_id": attempt}),
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["amount"], 29900)
            self.assertEqual(sdk.return_value.order.create.call_count, 1)
        self.assertEqual(CheckoutOrder.objects.get().mode, "live")
        self.assertFalse(Subscription.objects.exists())

    def test_live_recurring_checkout_uses_its_own_provider_plan(self):
        self.publish_local_plans()
        select_plan(tenant=self.tenant, actor=self.owner, plan_code=self.basic.code)

        def provider(method, path, data=None):
            if method == "GET":
                return self.provider_plan(method, path)
            self.assertEqual(path, "subscriptions")
            self.assertEqual(data["plan_id"], "plan_LiveBasic")
            self.assertEqual(data["total_count"], 12)
            return {
                "id": "sub_LiveSynthetic",
                "entity": "subscription",
                "plan_id": data["plan_id"],
                "status": "created",
                "quantity": 1,
                "total_count": 12,
                "notes": data["notes"],
                "short_url": "https://rzp.io/i/LiveSynthetic",
            }

        with patch("apps.billing.services.api", side_effect=provider):
            self.assertEqual(
                start_checkout(
                    tenant=self.tenant, actor=self.owner, plan_code=self.basic.code
                ),
                "https://rzp.io/i/LiveSynthetic",
            )
        self.assertEqual(Subscription.objects.get().plan.mode, "live")

    def test_live_configuration_rejects_test_keys_for_both_integrations(self):
        with override_settings(RAZORPAY_KEY_ID="rzp_test_synthetic"):
            self.assertEqual(
                {error.id for error in billing_configuration(None)},
                {"billing.E002", "billing.E004"},
            )
            with patch("apps.billing.services.api") as provider:
                report = live_billing_readiness()
                provider.assert_not_called()
        self.assertFalse(report["ready"])

    def test_live_webhook_rejects_test_secret_and_stores_live_mode(self):
        body = json.dumps(
            {
                "event": "subscription.charged",
                "payload": {"subscription": {"entity": {"id": "sub_LiveSynthetic"}}},
            }
        ).encode()

        def signature(secret):
            return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

        with self.assertRaises(PermissionDenied):
            accept_webhook(
                body, signature(CONFIG["RAZORPAY_WEBHOOK_SECRETS"][0]), "evt_Test"
            )
        event = accept_webhook(body, signature("synthetic-live-webhook"), "evt_Live")
        self.assertEqual(event.mode, "live")
        self.assertEqual(BillingEvent.objects.count(), 1)

    def test_live_plan_provisioning_and_publication_require_operator_verification(self):
        operator = get_user_model().objects.create_superuser(
            "live-admin@example.test", "synthetic-only-test-password"
        )
        EmailAddress.objects.create(user=operator, email=operator.email, verified=True)
        TOTP.activate(operator, "JBSWY3DPEHPK3PXP")
        remote = {
            "id": "plan_LiveCreated",
            "entity": "plan",
            "period": "monthly",
            "interval": 1,
            "item": {"amount": 29900, "currency": "INR"},
            "notes": {"app_plan": str(self.basic.pk)},
        }
        with patch("apps.billing.plans.api", return_value=remote) as provider:
            with self.assertRaises(PermissionDenied):
                provision_plan(plan_id=self.basic.pk, actor=self.owner)
            provider.assert_not_called()
            provision_plan(plan_id=self.basic.pk, actor=operator)
        with patch("apps.billing.services.api", return_value=remote):
            publish_plan(plan_id=self.basic.pk, actor=operator)
        self.basic.refresh_from_db()
        self.assertTrue(self.basic.published)
        self.assertEqual(self.basic.mode, "live")

    def test_live_preflight_checks_provider_and_heartbeat_without_writing(self):
        self.publish_local_plans()
        self.healthy_maintenance()
        before = list(BillingPlan.objects.values())
        with patch(
            "apps.billing.services.api", side_effect=self.provider_plan
        ) as provider:
            output = io.StringIO()
            call_command("check_live_billing", stdout=output)
        report = json.loads(output.getvalue())
        self.assertTrue(report["ready"])
        self.assertEqual(report["provider_verified_plans"], 2)
        self.assertEqual(provider.call_count, 2)
        self.assertEqual(list(BillingPlan.objects.values()), before)
        self.assertFalse(Subscription.objects.exists())
        self.assertFalse(CheckoutOrder.objects.exists())
        self.assertFalse(report["provider_writes"])

    def test_live_preflight_never_accepts_test_catalogue_or_test_heartbeat(self):
        now = timezone.now()
        BillingMaintenance.objects.create(
            mode="test", started_at=now, finished_at=now, succeeded_at=now
        )
        report = live_billing_readiness()
        self.assertFalse(report["ready"])
        self.assertIn("published_live_plans_required", report["issues"])
        self.assertIn("live_maintenance_not_healthy", report["issues"])

    def test_live_preflight_provider_failure_is_sanitized_and_returns_nonzero(self):
        self.publish_local_plans()
        self.healthy_maintenance()
        with patch("apps.billing.services.api", side_effect=BillingUnavailable):
            output = io.StringIO()
            with self.assertRaises(CommandError):
                call_command("check_live_billing", stdout=output)
        report = json.loads(output.getvalue())
        self.assertFalse(report["ready"])
        self.assertIn("live_provider_plan_verification_failed", report["issues"])
        self.assertNotIn(LIVE_CONFIG["RAZORPAY_KEY_SECRET"], output.getvalue())

    @override_settings(RAZORPAY_MODE="test")
    def test_preflight_in_test_mode_makes_no_provider_requests(self):
        with patch("apps.billing.services.api") as provider:
            report = live_billing_readiness()
        provider.assert_not_called()
        self.assertEqual(report["issues"], ["live_mode_required"])
