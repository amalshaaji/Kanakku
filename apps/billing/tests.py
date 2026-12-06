import hashlib
import hmac
import io
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from unittest.mock import patch

from allauth.account.models import EmailAddress
from allauth.mfa.totp.internal.auth import TOTP
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.billing.checks import billing_configuration
from apps.billing.models import BillingEvent, BillingPlan, Subscription
from apps.billing.provider import BillingUnavailable, configured
from apps.billing.services import (
    accept_webhook,
    access_is_current,
    bind_provider_reference,
    invoice_usage,
    process_event,
    reconcile,
    start_checkout,
)
from apps.sales.models import Invoice
from apps.sales.test_workflow import FinancialFixtures
from apps.tenants.models import Tenant

CONFIG = {
    "RAZORPAY_ENABLED": True,
    "RAZORPAY_MODE": "test",
    "RAZORPAY_KEY_ID": "rzp_test_synthetic",
    "RAZORPAY_KEY_SECRET": "synthetic-api-secret",
    "RAZORPAY_WEBHOOK_SECRETS": ["synthetic-webhook-secret"],
}


class BillingFixtures(FinancialFixtures):
    def setUp(self):
        super().setUp()
        self.plan = BillingPlan.objects.create(
            code="monthly-test",
            name="Monthly test fixture",
            amount_paise=49900,
            billing_cycles=12,
            razorpay_plan_id="plan_Synthetic",
            published=True,
            monthly_invoice_limit=1,
        )

    def subscription(self, **overrides):
        now = timezone.now()
        return Subscription.objects.create(
            tenant=self.tenant,
            plan=self.plan,
            **{
                "provider_id": "sub_Synthetic",
                "status": "active",
                "current_start": now - timedelta(days=1),
                "current_end": now + timedelta(days=29),
                "last_synced_at": now,
                **overrides,
            },
        )

    def remote(self, subscription, **overrides):
        now = timezone.now()
        return {
            "id": subscription.provider_id or "sub_Synthetic",
            "entity": "subscription",
            "plan_id": self.plan.razorpay_plan_id,
            "quantity": 1,
            "total_count": 12,
            "status": "active",
            "paid_count": 1,
            "current_start": int((now - timedelta(days=1)).timestamp()),
            "current_end": int((now + timedelta(days=29)).timestamp()),
            "notes": {"app_subscription": str(subscription.pk)},
            "short_url": "https://rzp.io/i/Synthetic",
            **overrides,
        }

    def remote_plan(self):
        return {
            "id": "plan_Synthetic",
            "period": "monthly",
            "interval": 1,
            "item": {"currency": "INR", "amount": 49900},
        }

    def event_body(self, provider_id="sub_Synthetic", event="subscription.activated"):
        return json.dumps(
            {
                "event": event,
                "payload": {"subscription": {"entity": {"id": provider_id}}},
            }
        ).encode()

    def signature(self, body):
        return hmac.new(
            CONFIG["RAZORPAY_WEBHOOK_SECRETS"][0].encode(), body, hashlib.sha256
        ).hexdigest()


@override_settings(**CONFIG)
class BillingTests(BillingFixtures, TestCase):
    def test_configuration_fails_closed_for_missing_or_mixed_mode_credentials(self):
        self.assertEqual(billing_configuration(None), [])
        with override_settings(
            RAZORPAY_KEY_ID="rzp_live_wrongmode", SUBSCRIPTIONS_ENFORCED=True
        ):
            ids = {error.id for error in billing_configuration(None)}
            self.assertEqual(ids, {"billing.E002", "billing.E003"})

    def test_platform_plan_command_is_audited_and_rejects_business_owner(self):
        values = {
            "code": "operator-monthly",
            "name": "Monthly",
            "amount_paise": 49900,
            "cycles": 12,
            "razorpay_plan_id": "plan_Operator",
        }
        with self.assertRaises(CommandError):
            call_command(
                "create_billing_plan",
                actor=str(self.owner.pk),
                **values,
                stdout=io.StringIO(),
            )
        admin = get_user_model().objects.create_superuser(
            "billing-admin@example.test", "synthetic-test-password"
        )
        EmailAddress.objects.create(user=admin, email=admin.email, verified=True)
        TOTP.activate(admin, "JBSWY3DPEHPK3PXP")
        call_command(
            "create_billing_plan", actor=str(admin.pk), **values, stdout=io.StringIO()
        )
        plan = BillingPlan.objects.get(code=values["code"])
        self.assertFalse(plan.published)
        self.assertEqual(
            AuditEvent.objects.filter(action="billing.plan_created").count(), 1
        )
        with self.assertRaises(CommandError):
            call_command(
                "create_billing_plan",
                actor=str(admin.pk),
                **values,
                stdout=io.StringIO(),
            )

    def test_reconciliation_audit_failure_rolls_back_access_grant(self):
        sub = self.subscription(status="created", last_synced_at=None)
        with (
            patch("apps.billing.services.api", return_value=self.remote(sub)),
            patch("apps.billing.services.record_event", side_effect=RuntimeError),
        ):
            with self.assertRaises(RuntimeError):
                reconcile(sub.pk)
        sub.refresh_from_db()
        self.assertEqual(sub.status, "created")
        self.assertIsNone(sub.last_synced_at)

    def test_overview_is_read_only_and_ignores_browser_payment_claims(self):
        response = self.client.get(
            reverse("billing:overview"), {"status": "paid", "tenant": str(uuid.uuid4())}
        )
        self.assertContains(response, "No subscription has been set up")
        self.assertContains(response, "Test billing")
        self.assertFalse(Subscription.objects.exists())
        self.assertEqual(self.client.post(reverse("billing:overview")).status_code, 405)

    def test_role_and_tenant_denials_precede_provider_calls(self):
        stranger = get_user_model().objects.create_user("billing-stranger@example.test")
        with patch("apps.billing.services.api") as api:
            with self.assertRaises(PermissionDenied):
                start_checkout(
                    tenant=self.tenant, actor=stranger, plan_code=self.plan.code
                )
            self.membership.role = "admin"
            self.membership.save()
            self.assertEqual(
                self.client.get(reverse("billing:overview")).status_code, 200
            )
            with self.assertRaises(PermissionDenied):
                start_checkout(
                    tenant=self.tenant, actor=self.owner, plan_code=self.plan.code
                )
            self.membership.role = "viewer"
            self.membership.save()
            self.assertEqual(
                self.client.get(reverse("billing:overview")).status_code, 403
            )
            api.assert_not_called()
        other = Tenant.objects.create(name="Private", slug="billing-private")
        Subscription.objects.create(
            tenant=other, plan=self.plan, provider_id="sub_Private"
        )
        self.assertEqual(Subscription.objects.filter(tenant=self.tenant).count(), 0)

    def test_checkout_verifies_price_and_reuses_existing_provider_subscription(self):
        def provider(method, path, data=None):
            if path.startswith("plans/"):
                return self.remote_plan()
            sub = Subscription.objects.get(tenant=self.tenant)
            if method == "POST":
                self.assertEqual(data["notes"], {"app_subscription": str(sub.pk)})
                self.assertFalse(data["customer_notify"])
                self.assertNotIn(self.owner.email, json.dumps(data))
            return self.remote(sub, status="created", paid_count=0)

        with patch("apps.billing.services.api", side_effect=provider) as api:
            for _ in range(2):
                self.assertEqual(
                    start_checkout(
                        tenant=self.tenant, actor=self.owner, plan_code=self.plan.code
                    ),
                    "https://rzp.io/i/Synthetic",
                )
            self.assertEqual(sum(c.args[0] == "POST" for c in api.call_args_list), 1)
        self.assertFalse(access_is_current(Subscription.objects.get()))
        self.assertEqual(
            AuditEvent.objects.filter(action="billing.checkout_started").count(), 1
        )

    def test_ambiguous_timeout_retains_attempt_and_never_recreates(self):
        def provider(method, path, data=None):
            if method == "POST":
                raise BillingUnavailable
            return self.remote_plan()

        with patch("apps.billing.services.api", side_effect=provider) as api:
            with self.assertRaises(BillingUnavailable):
                start_checkout(
                    tenant=self.tenant, actor=self.owner, plan_code=self.plan.code
                )
            with self.assertRaises(ValidationError):
                start_checkout(
                    tenant=self.tenant, actor=self.owner, plan_code=self.plan.code
                )
            self.assertEqual(sum(c.args[0] == "POST" for c in api.call_args_list), 1)
        sub = Subscription.objects.get()
        self.assertIsNone(sub.provider_id)
        with patch("apps.billing.services.api", return_value=self.remote(sub)):
            recovered = bind_provider_reference(sub.pk, "sub_Synthetic")
        self.assertTrue(access_is_current(recovered))

    def test_mismatched_plan_and_external_checkout_url_are_rejected(self):
        with patch(
            "apps.billing.services.api",
            return_value={**self.remote_plan(), "period": "yearly"},
        ):
            with self.assertRaises(BillingUnavailable):
                start_checkout(
                    tenant=self.tenant, actor=self.owner, plan_code=self.plan.code
                )
        self.assertFalse(Subscription.objects.exists())
        sub = self.subscription(status="created")
        with patch(
            "apps.billing.services.api",
            side_effect=[
                self.remote_plan(),
                self.remote(
                    sub, status="created", short_url="https://evil.example/i/checkout"
                ),
            ],
        ):
            with self.assertRaises(BillingUnavailable):
                start_checkout(
                    tenant=self.tenant, actor=self.owner, plan_code=self.plan.code
                )

    def test_checkout_is_post_only_csrf_protected_and_disabled_without_keys(self):
        self.assertEqual(self.client.get(reverse("billing:checkout")).status_code, 405)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.owner)
        self.assertEqual(
            csrf.post(
                reverse("billing:checkout"), {"plan": self.plan.code}
            ).status_code,
            403,
        )
        with override_settings(RAZORPAY_KEY_ID="rzp_live_wrongmode"):
            self.assertFalse(configured())
            with self.assertRaises(BillingUnavailable):
                start_checkout(
                    tenant=self.tenant, actor=self.owner, plan_code=self.plan.code
                )
        self.assertFalse(Subscription.objects.exists())

        self.tenant.currency = "USD"
        with patch("apps.billing.services.api") as api:
            with self.assertRaises(ValidationError):
                start_checkout(
                    tenant=self.tenant, actor=self.owner, plan_code=self.plan.code
                )
            api.assert_not_called()

    def test_webhook_is_durable_signed_deduplicated_and_does_no_provider_io(self):
        body = self.event_body()
        with patch("apps.billing.services.api") as api:
            for _ in range(2):
                response = self.client.post(
                    reverse("billing:webhook"),
                    body,
                    content_type="application/json",
                    HTTP_X_RAZORPAY_SIGNATURE=self.signature(body),
                    HTTP_X_RAZORPAY_EVENT_ID="evt_synthetic",
                )
                self.assertEqual(response.status_code, 202)
            api.assert_not_called()
        self.assertEqual(BillingEvent.objects.count(), 1)
        self.assertFalse(Subscription.objects.exists())
        other_body = self.event_body(event="subscription.cancelled")
        with self.assertRaises(ValidationError):
            accept_webhook(other_body, self.signature(other_body), "evt_synthetic")
        self.assertIsNone(BillingEvent.objects.get().processed_at)

    @override_settings(RAZORPAY_ENABLED=False, RAZORPAY_WEBHOOKS_ENABLED=True)
    def test_webhook_only_accepts_signed_events_without_enabling_checkout(self):
        body = self.event_body()
        url = reverse("billing:webhook")
        args = {
            "content_type": "application/json",
            "HTTP_X_RAZORPAY_EVENT_ID": "evt_one",
        }
        self.assertEqual(self.client.post(url, body, **args).status_code, 403)
        self.assertFalse(BillingEvent.objects.exists())
        response = self.client.post(
            url, body, HTTP_X_RAZORPAY_SIGNATURE=self.signature(body), **args
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(BillingEvent.objects.count(), 1)
        self.assertFalse(Subscription.objects.exists())
        self.assertFalse(configured())

    def test_bad_webhook_signature_json_and_size_never_mutate_billing(self):
        body = self.event_body()
        for content, signature, status in [
            (body, "bad", 403),
            (b"{}", self.signature(b"{}"), 400),
            (b"x" * 65537, "bad", 413),
        ]:
            response = self.client.post(
                reverse("billing:webhook"),
                content,
                content_type="application/json",
                HTTP_X_RAZORPAY_SIGNATURE=signature,
                HTTP_X_RAZORPAY_EVENT_ID="evt_bad",
            )
            self.assertEqual(response.status_code, status)
        self.assertFalse(BillingEvent.objects.exists())

    def test_stale_event_uses_current_provider_state_and_processing_is_idempotent(self):
        sub = self.subscription()
        body = self.event_body()  # Old activation delivered after cancellation.
        event = accept_webhook(body, self.signature(body), "evt_old")
        with patch(
            "apps.billing.services.api",
            return_value=self.remote(sub, status="cancelled"),
        ) as api:
            process_event(event.pk)
            process_event(event.pk)
            api.assert_called_once()
        sub.refresh_from_db()
        self.assertEqual(sub.status, "cancelled")
        self.assertFalse(access_is_current(sub))
        self.assertEqual(
            AuditEvent.objects.filter(action="billing.subscription_reconciled").count(),
            1,
        )

    def test_reconciliation_failure_keeps_event_pending_and_does_not_grant_access(self):
        sub = self.subscription(status="created", last_synced_at=None)
        body = self.event_body()
        event = accept_webhook(body, self.signature(body), "evt_retry")
        with patch(
            "apps.billing.services.api",
            return_value=self.remote(
                sub, notes={"app_subscription": str(uuid.uuid4())}
            ),
        ):
            with self.assertRaises(BillingUnavailable):
                process_event(event.pk)
        event.refresh_from_db()
        sub.refresh_from_db()
        self.assertIsNone(event.processed_at)
        self.assertFalse(access_is_current(sub))
        with patch(
            "apps.billing.services.api", return_value=self.remote(sub, paid_count=0)
        ):
            with self.assertRaises(BillingUnavailable):
                reconcile(sub.pk)

    @override_settings(SUBSCRIPTIONS_ENFORCED=True)
    def test_quota_enforces_backend_with_replay_and_correction_access_preserved(self):
        sub = self.subscription()
        draft = self.draft()
        key = uuid.uuid4()
        invoice = self.issue(draft, key=key)
        self.assertEqual(self.issue(draft, key=key).pk, invoice.pk)
        with self.assertRaises(ValidationError):
            self.issue()
        self.assertEqual(invoice_usage(self.tenant), 1)
        sub.status = "cancelled"
        sub.save()
        self.issue(self.note(invoice))
        self.pay(invoice, "10")
        self.assertEqual(
            self.client.get(reverse("sales:detail", args=[invoice.pk])).status_code, 200
        )

    @override_settings(SUBSCRIPTIONS_ENFORCED=True)
    def test_expired_stale_missing_and_wrong_mode_subscriptions_deny_new_issuance(self):
        with self.assertRaises(ValidationError):
            self.issue()
        sub = self.subscription()
        now = timezone.now()
        for changes in [
            {"current_end": now},
            {"last_synced_at": now - timedelta(hours=25)},
            {"status": "pending"},
            {"status": "authenticated"},
        ]:
            with transaction_values(sub, changes):
                with self.assertRaises(ValidationError):
                    self.issue()
        with override_settings(RAZORPAY_MODE="live"):
            with self.assertRaises(ValidationError):
                self.issue()

    def test_usage_uses_tenant_calendar_month_and_excludes_corrections(self):
        before = datetime(2026, 12, 31, 18, 29, tzinfo=UTC)
        after = datetime(2026, 12, 31, 18, 31, tzinfo=UTC)
        with patch("apps.sales.services.timezone.now", return_value=after):
            invoice = self.issue()
            self.issue(self.note(invoice))
        self.assertEqual(invoice_usage(self.tenant, before), 0)
        self.assertEqual(invoice_usage(self.tenant, after), 1)

    def test_unknown_event_does_not_starve_later_events_in_worker_batches(self):
        sub = self.subscription()
        for provider, event_id in [
            ("sub_Unbound", "evt_unbound"),
            (sub.provider_id, "evt_known"),
        ]:
            body = self.event_body(provider)
            accept_webhook(body, self.signature(body), event_id)
        with self.assertRaises(CommandError):
            call_command("process_billing_events", limit=1, stdout=io.StringIO())
        with patch("apps.billing.services.api", return_value=self.remote(sub)):
            call_command("process_billing_events", limit=1, stdout=io.StringIO())
        self.assertIsNotNone(
            BillingEvent.objects.get(provider_event_id="evt_known").processed_at
        )


class transaction_values:
    def __init__(self, subscription, values):
        self.subscription, self.values = subscription, values

    def __enter__(self):
        self.previous = {k: getattr(self.subscription, k) for k in self.values}
        for k, v in self.values.items():
            setattr(self.subscription, k, v)
        self.subscription.save()

    def __exit__(self, *args):
        for k, v in self.previous.items():
            setattr(self.subscription, k, v)
        self.subscription.save()


@override_settings(SUBSCRIPTIONS_ENFORCED=True, RAZORPAY_MODE="test")
class BillingConcurrencyTests(BillingFixtures, TransactionTestCase):
    def test_concurrent_issuance_cannot_exceed_plan_limit(self):
        self.subscription()
        drafts = [self.draft(), self.draft()]
        barrier = Barrier(2)

        def issue(draft):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                self.issue(draft)
                return "issued"
            except ValidationError:
                return "limited"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(issue, drafts))
        self.assertCountEqual(outcomes, ["issued", "limited"])
        self.assertEqual(
            Invoice.objects.filter(tenant=self.tenant, state="issued").count(), 1
        )
