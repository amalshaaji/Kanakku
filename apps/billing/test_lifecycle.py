import io
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, close_old_connections, transaction
from django.http import Http404
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.billing.maintenance import billing_health, run_maintenance
from apps.billing.models import BillingEvent, BillingMaintenance, Subscription
from apps.billing.provider import BillingUnavailable
from apps.billing.services import access_is_current, cancel_subscription, reconcile
from apps.billing.tests import CONFIG, BillingFixtures


@override_settings(**CONFIG)
class CancellationTests(BillingFixtures, TestCase):
    def cancel(self, sub, **kwargs):
        return cancel_subscription(
            tenant=self.tenant,
            actor=self.owner,
            subscription_id=sub.pk,
            confirmed=True,
            **kwargs,
        )

    def test_cycle_end_cancellation_preserves_paid_access_and_replay_is_safe(self):
        sub = self.subscription()
        remote = self.remote(sub)
        with patch("apps.billing.services.api", return_value=remote) as provider:
            result = self.cancel(sub)
            self.assertEqual(provider.call_count, 2)
            provider.assert_called_with(
                "POST",
                f"subscriptions/{sub.provider_id}/cancel",
                {"cancel_at_cycle_end": True},
            )
            self.assertTrue(access_is_current(result))
            self.cancel(sub)
            self.assertEqual(provider.call_count, 2)
        self.assertIsNotNone(result.cancellation_confirmed_at)
        self.assertFalse(access_is_current(result, result.cancellation_effective_at))
        self.assertEqual(
            AuditEvent.objects.filter(action="billing.cancellation_confirmed").count(),
            1,
        )

    def test_unknown_provider_result_retains_request_and_blocks_repeated_post(self):
        sub = self.subscription()
        with patch(
            "apps.billing.services.api",
            side_effect=[self.remote(sub), BillingUnavailable()],
        ) as provider:
            with self.assertRaises(BillingUnavailable):
                self.cancel(sub)
            sub.refresh_from_db()
            self.assertIsNotNone(sub.cancellation_requested_at)
            self.assertIsNone(sub.cancellation_confirmed_at)
            with self.assertRaises(ValidationError):
                self.cancel(sub)
            self.assertEqual(provider.call_count, 2)

    def test_owner_confirmation_and_tenant_scope_precede_provider_requests(self):
        sub = self.subscription()
        with patch("apps.billing.services.api") as provider:
            with self.assertRaises(ValidationError):
                cancel_subscription(
                    tenant=self.tenant,
                    actor=self.owner,
                    subscription_id=sub.pk,
                    confirmed=False,
                )
            with self.assertRaises(Http404):
                cancel_subscription(
                    tenant=self.tenant,
                    actor=self.owner,
                    subscription_id=uuid.uuid4(),
                    confirmed=True,
                )
            for role in ("admin", "manager", "staff", "viewer"):
                self.membership.role = role
                self.membership.save()
                with self.assertRaises(PermissionDenied):
                    self.cancel(sub)
            provider.assert_not_called()

    def test_final_cycle_does_not_send_cancellation_or_create_uncertain_request(self):
        sub = self.subscription()
        with patch(
            "apps.billing.services.api", return_value=self.remote(sub, paid_count=12)
        ) as provider:
            with self.assertRaisesMessage(ValidationError, "final paid cycle"):
                self.cancel(sub)
            self.assertEqual(provider.call_count, 1)
        sub.refresh_from_db()
        self.assertIsNone(sub.cancellation_requested_at)

    def test_period_change_or_foreign_response_does_not_confirm_cancellation(self):
        sub = self.subscription()
        remote = self.remote(sub)
        with patch(
            "apps.billing.services.api",
            side_effect=[remote, {**remote, "id": "sub_Foreign"}],
        ):
            with self.assertRaises(BillingUnavailable):
                self.cancel(sub)
        sub.refresh_from_db()
        self.assertIsNone(sub.cancellation_confirmed_at)

    def test_cancelled_provider_state_retains_only_confirmed_current_paid_period(self):
        sub = self.subscription()
        with patch("apps.billing.services.api", return_value=self.remote(sub)):
            self.cancel(sub)
        with patch(
            "apps.billing.services.api",
            return_value=self.remote(sub, status="cancelled"),
        ):
            result = reconcile(sub.pk)
        self.assertTrue(access_is_current(result))
        self.assertFalse(access_is_current(result, result.cancellation_effective_at))

    def test_later_provider_period_never_extends_cancelled_access(self):
        sub = self.subscription()
        with patch("apps.billing.services.api", return_value=self.remote(sub)):
            result = self.cancel(sub)
        result.current_end += timedelta(days=30)
        self.assertFalse(access_is_current(result, result.cancellation_effective_at))

    def test_completed_final_paid_cycle_retains_access_only_until_its_end(self):
        sub = self.subscription()
        with patch(
            "apps.billing.services.api",
            return_value=self.remote(sub, status="completed", paid_count=12),
        ):
            result = reconcile(sub.pk)
        self.assertTrue(access_is_current(result))
        self.assertFalse(access_is_current(result, result.current_end))
        result.paid_cycles = 11
        self.assertFalse(access_is_current(result))

    def test_request_audit_failure_prevents_outbound_cancellation(self):
        sub = self.subscription()
        # Reconcile first, avoiding a status-change audit in the tested request.
        remote = self.remote(sub)
        with patch("apps.billing.services.api", return_value=remote):
            reconcile(sub.pk)
        with (
            patch("apps.billing.services.api", return_value=remote) as provider,
            patch("apps.billing.services.record_event", side_effect=RuntimeError),
        ):
            with self.assertRaises(RuntimeError):
                self.cancel(sub)
            self.assertEqual(provider.call_count, 1)
        sub.refresh_from_db()
        self.assertIsNone(sub.cancellation_requested_at)

    def test_confirmation_requires_request_at_database_boundary(self):
        sub = self.subscription()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Subscription.objects.filter(pk=sub.pk).update(
                cancellation_confirmed_at=timezone.now()
            )

    def test_http_confirmation_is_post_only_csrf_protected_and_owner_only(self):
        sub = self.subscription()
        self.assertContains(
            self.client.get(reverse("billing:cancellation_review")),
            "Confirm stop renewals",
        )
        self.assertEqual(self.client.get(reverse("billing:cancel")).status_code, 405)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.owner)
        self.assertEqual(csrf.post(reverse("billing:cancel")).status_code, 403)
        self.membership.role = "admin"
        self.membership.save()
        self.assertEqual(
            self.client.get(reverse("billing:cancellation_review")).status_code, 403
        )
        self.assertEqual(
            self.client.post(
                reverse("billing:cancel"),
                {
                    "subscription": str(sub.pk),
                    "confirm": "yes",
                },
            ).status_code,
            403,
        )

    def test_http_success_and_uncertain_result_have_distinct_messages(self):
        sub = self.subscription()
        with patch("apps.billing.services.api", return_value=self.remote(sub)):
            response = self.client.post(
                reverse("billing:cancel"),
                {
                    "subscription": str(sub.pk),
                    "confirm": "yes",
                },
                follow=True,
            )
        self.assertContains(response, "Renewals will stop")
        self.assertNotContains(response, "Confirm stop renewals")


@override_settings(**CONFIG)
class MaintenanceTests(BillingFixtures, TestCase):
    def test_subscription_reconciliation_runs_even_when_event_processing_fails(self):
        sub = self.subscription(status="created")
        BillingEvent.objects.create(
            mode="test",
            provider_event_id="evt_Unbound",
            provider_subscription_id="sub_Unbound",
            event_type="subscription.activated",
            body_sha256="0" * 64,
        )
        with patch("apps.billing.services.api", return_value=self.remote(sub)):
            counts = run_maintenance(1)
        self.assertEqual(
            counts,
            {
                "events": 0,
                "subscriptions": 1,
                "orders": 0,
                "failures": 1,
            },
        )
        sub.refresh_from_db()
        self.assertTrue(access_is_current(sub))
        self.assertEqual(BillingMaintenance.objects.get().failures, 1)

    def test_failed_oldest_subscription_rotates_instead_of_starving_later_records(self):
        from apps.tenants.models import Tenant

        sub = self.subscription()
        tenant = Tenant.objects.create(name="Other billing", slug="other-billing")
        other = Subscription.objects.create(
            tenant=tenant, plan=self.plan, provider_id="sub_Other"
        )
        with patch(
            "apps.billing.maintenance.reconcile", side_effect=BillingUnavailable
        ):
            run_maintenance(1)
        first = Subscription.objects.exclude(last_attempted_at=None).get()
        with patch("apps.billing.maintenance.reconcile") as provider:
            run_maintenance(1)
            provider.assert_called_once_with(other.pk if first.pk == sub.pk else sub.pk)

    def test_empty_successful_run_records_heartbeat_and_health_outputs_counts_only(
        self,
    ):
        self.assertIn("maintenance_stale", billing_health()["issues"])
        run_maintenance(1)
        self.assertTrue(billing_health()["healthy"])
        output = io.StringIO()
        call_command("check_billing_health", stdout=output)
        self.assertNotIn(CONFIG["RAZORPAY_KEY_SECRET"], output.getvalue())
        self.assertNotIn(self.owner.email, output.getvalue())

    def test_stale_events_ambiguous_creation_and_unconfirmed_cancel_are_reported(self):
        old = timezone.now() - timedelta(hours=2)
        sub = self.subscription(
            provider_id=None,
            cancellation_requested_at=old,
            cancellation_effective_at=timezone.now() + timedelta(days=1),
        )
        Subscription.objects.filter(pk=sub.pk).update(created_at=old)
        event = BillingEvent.objects.create(
            mode="test",
            provider_event_id="evt_Stale",
            provider_subscription_id="sub_Unbound",
            event_type="subscription.activated",
            body_sha256="0" * 64,
        )
        BillingEvent.objects.filter(pk=event.pk).update(received_at=old)
        result = billing_health()
        for issue in (
            "unbound_subscriptions",
            "unconfirmed_cancellations",
            "overdue_events",
        ):
            self.assertIn(issue, result["issues"])
        with self.assertRaises(CommandError):
            call_command("check_billing_health", stdout=io.StringIO())

    def test_unexpected_failure_records_failed_heartbeat_and_releases_lock(self):
        self.subscription()
        with patch("apps.billing.maintenance.reconcile", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                run_maintenance(1)
        self.assertEqual(BillingMaintenance.objects.get().failures, 1)
        with patch("apps.billing.maintenance.reconcile"):
            run_maintenance(1)
        self.assertEqual(BillingMaintenance.objects.get().failures, 0)

    def test_invalid_limits_and_disabled_configuration_do_not_create_heartbeat(self):
        for limit in (0, 101, True):
            with self.assertRaises(ValidationError):
                run_maintenance(limit)
        with override_settings(RAZORPAY_ENABLED=False, RAZORPAY_STANDARD_ENABLED=False):
            with self.assertRaises(BillingUnavailable):
                run_maintenance(1)
        self.assertFalse(BillingMaintenance.objects.exists())


@override_settings(**CONFIG)
class BillingLifecycleConcurrencyTests(BillingFixtures, TransactionTestCase):
    def test_concurrent_cancellation_requests_send_only_one_provider_post(self):
        sub = self.subscription()
        barrier = Barrier(2)

        def cancel():
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                cancel_subscription(
                    tenant=self.tenant,
                    actor=self.owner,
                    subscription_id=sub.pk,
                    confirmed=True,
                )
                return "confirmed"
            except ValidationError:
                return "pending"
            finally:
                close_old_connections()

        with (
            patch("apps.billing.services.api", return_value=self.remote(sub)) as api,
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            results = list(pool.map(lambda _: cancel(), range(2)))
        self.assertIn("confirmed", results)
        self.assertEqual(sum(call.args[0] == "POST" for call in api.call_args_list), 1)

    def test_overlapping_maintenance_runs_are_rejected(self):
        entered, release = Event(), Event()

        def work(limit):
            entered.set()
            if not release.wait(timeout=5):
                raise RuntimeError("Test timed out")
            return {"failures": 0}

        def first_run():
            close_old_connections()
            try:
                return run_maintenance(1)
            finally:
                close_old_connections()

        with (
            patch("apps.billing.maintenance._run_maintenance", side_effect=work),
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            future = pool.submit(first_run)
            try:
                self.assertTrue(entered.wait(timeout=5))
                with self.assertRaisesMessage(ValidationError, "in progress"):
                    run_maintenance(1)
            finally:
                release.set()
            self.assertEqual(future.result(timeout=5), {"failures": 0})
