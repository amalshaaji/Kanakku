import importlib
import io
from types import SimpleNamespace
from unittest.mock import patch

from allauth.account.models import EmailAddress
from django.apps import apps
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.billing.models import BillingPlan
from apps.billing.plans import provision_plan, publish_plan, recover_plan
from apps.billing.provider import BillingUnavailable
from apps.billing.services import start_checkout
from apps.billing.tests import CONFIG, BillingFixtures


@override_settings(**CONFIG)
class PlanProvisioningTests(BillingFixtures, TestCase):
    def test_basic_and_pro_catalogue_has_approved_prices_without_checkout(self):
        migration = importlib.import_module(
            "apps.billing.migrations.0005_basic_and_pro_plans"
        )
        self.plan.published = False
        self.plan.save()
        self.draft_plan.visible = False
        self.draft_plan.save()
        for _ in range(2):
            migration.basic_and_pro(apps, SimpleNamespace(connection=connection))
        basic = BillingPlan.objects.get(code="monthly-299-inr-v1-test")
        pro = BillingPlan.objects.get(code="pro-499-inr-v1-test")
        self.assertEqual((basic.name, basic.amount_paise), ("Basic", 29900))
        self.assertEqual((pro.name, pro.amount_paise), ("Pro", 49900))
        for plan in [basic, pro]:
            self.assertEqual(plan.billing_cycles, 12)
            self.assertIsNone(plan.monthly_invoice_limit)
            self.assertTrue(plan.visible)
            self.assertFalse(plan.published)
            self.assertIsNone(plan.razorpay_plan_id)
        response = self.client.get(reverse("billing:overview"))
        self.assertContains(response, "Basic")
        self.assertContains(response, "Pro")
        self.assertContains(response, "₹299.00", count=1)
        self.assertContains(response, "₹499.00", count=1)
        self.assertNotContains(response, "Continue to Razorpay")

    def test_catalogue_update_preserves_existing_subscription_plan_binding(self):
        migration = importlib.import_module(
            "apps.billing.migrations.0005_basic_and_pro_plans"
        )
        migration.basic_and_pro(apps, SimpleNamespace(connection=connection))
        basic = BillingPlan.objects.get(code="monthly-299-inr-v1-test")
        basic.razorpay_plan_id = "plan_BasicBound"
        basic.published = True
        basic.save()
        migration.basic_and_pro(apps, SimpleNamespace(connection=connection))
        basic.refresh_from_db()
        self.assertEqual(basic.razorpay_plan_id, "plan_BasicBound")
        self.assertTrue(basic.published)
        self.assertEqual(
            BillingPlan.objects.filter(code="pro-499-inr-v1-test").count(), 1
        )

    def setUp(self):
        super().setUp()
        self.operator = get_user_model().objects.create_superuser(
            "plan-admin@example.test", "synthetic-only-test-password"
        )
        EmailAddress.objects.create(
            user=self.operator, email=self.operator.email, verified=True
        )
        self.draft_plan = BillingPlan.objects.create(
            code="monthly-draft-fixture",
            name="Monthly",
            amount_paise=29900,
            billing_cycles=12,
            monthly_invoice_limit=None,
            visible=True,
        )

    def remote_plan(self, **overrides):
        return {
            "id": "plan_Created",
            "entity": "plan",
            "period": "monthly",
            "interval": 1,
            "item": {"name": "Monthly", "amount": 29900, "currency": "INR"},
            "notes": {"app_plan": str(self.draft_plan.pk)},
            **overrides,
        }

    def test_approved_draft_is_visible_at_299_but_cannot_start_checkout(self):
        seed = importlib.import_module(
            "apps.billing.migrations.0004_approved_monthly_plan"
        )
        for _ in range(2):
            seed.approved_monthly_plan(apps, SimpleNamespace(connection=connection))
        plan = BillingPlan.objects.get(code="monthly-299-inr-v1-test")
        self.assertEqual(
            (plan.amount_paise, plan.billing_cycles, plan.monthly_invoice_limit),
            (29900, 12, None),
        )
        self.assertTrue(plan.visible)
        self.assertFalse(plan.published)
        self.assertIsNone(plan.razorpay_plan_id)
        response = self.client.get(reverse("billing:overview"))
        self.assertContains(response, "₹299.00")
        self.assertContains(response, "12 monthly billing cycles")
        self.assertContains(response, "Payments for this plan are not enabled yet")
        with patch("apps.billing.services.api") as api:
            with self.assertRaises(Http404):
                start_checkout(
                    tenant=self.tenant, actor=self.owner, plan_code=plan.code
                )
            api.assert_not_called()

    def test_provider_plan_creation_is_once_only_audited_and_monthly_inr(self):
        with patch("apps.billing.plans.api", return_value=self.remote_plan()) as api:
            plan = provision_plan(plan_id=self.draft_plan.pk, actor=self.operator)
            self.assertEqual(plan.razorpay_plan_id, "plan_Created")
            self.assertFalse(plan.published)
            api.assert_called_once_with(
                "POST",
                "plans",
                {
                    "period": "monthly",
                    "interval": 1,
                    "item": {"name": "Monthly", "amount": 29900, "currency": "INR"},
                    "notes": {"app_plan": str(self.draft_plan.pk)},
                },
            )
        with patch("apps.billing.services.api", return_value=self.remote_plan()) as api:
            provision_plan(plan_id=plan.pk, actor=self.operator)
            api.assert_called_once_with("GET", "plans/plan_Created")
        self.assertEqual(
            AuditEvent.objects.filter(action="billing.plan_provisioned").count(), 1
        )

    def test_ambiguous_creation_is_not_retried_and_recovery_verifies_binding(self):
        with patch("apps.billing.plans.api", side_effect=BillingUnavailable) as api:
            with self.assertRaises(BillingUnavailable):
                provision_plan(plan_id=self.draft_plan.pk, actor=self.operator)
            with self.assertRaises(ValidationError):
                provision_plan(plan_id=self.draft_plan.pk, actor=self.operator)
            api.assert_called_once()
        self.draft_plan.refresh_from_db()
        self.assertIsNotNone(self.draft_plan.provisioning_started_at)
        self.assertIsNone(self.draft_plan.razorpay_plan_id)
        with patch(
            "apps.billing.plans.api",
            return_value=self.remote_plan(notes={"app_plan": "wrong"}),
        ):
            with self.assertRaises(BillingUnavailable):
                recover_plan(
                    plan_id=self.draft_plan.pk,
                    provider_id="plan_Created",
                    actor=self.operator,
                )
        with patch("apps.billing.plans.api", return_value=self.remote_plan()):
            recovered = recover_plan(
                plan_id=self.draft_plan.pk,
                provider_id="plan_Created",
                actor=self.operator,
            )
        self.assertEqual(recovered.razorpay_plan_id, "plan_Created")
        self.assertFalse(recovered.published)

    def test_publication_requires_valid_provider_price_and_is_audited_once(self):
        with self.assertRaises(ValidationError):
            publish_plan(plan_id=self.draft_plan.pk, actor=self.operator)
        self.draft_plan.razorpay_plan_id = "plan_Created"
        self.draft_plan.save()
        with patch(
            "apps.billing.services.api",
            return_value=self.remote_plan(item={"amount": 30000, "currency": "INR"}),
        ):
            with self.assertRaises(BillingUnavailable):
                publish_plan(plan_id=self.draft_plan.pk, actor=self.operator)
        with patch("apps.billing.services.api", return_value=self.remote_plan()):
            for _ in range(2):
                publish_plan(plan_id=self.draft_plan.pk, actor=self.operator)
        self.draft_plan.refresh_from_db()
        self.assertTrue(self.draft_plan.published)
        self.assertEqual(
            AuditEvent.objects.filter(action="billing.plan_published").count(), 1
        )

    def test_business_owner_and_revoked_operator_cannot_provision_or_publish(self):
        with patch("apps.billing.plans.api") as api:
            for service in [provision_plan, publish_plan]:
                with self.assertRaises(PermissionDenied):
                    service(plan_id=self.draft_plan.pk, actor=self.owner)
            self.operator.is_staff = False
            self.operator.save()
            with self.assertRaises(PermissionDenied):
                provision_plan(plan_id=self.draft_plan.pk, actor=self.operator)
            api.assert_not_called()

    def test_plan_provisioning_still_requires_active_verified_staff_superuser(self):
        with patch("apps.billing.plans.api") as api:
            for field in ("is_active", "is_staff", "is_superuser"):
                with self.subTest(field=field):
                    get_user_model().objects.filter(pk=self.operator.pk).update(
                        **{field: False}
                    )
                    with self.assertRaises(PermissionDenied):
                        provision_plan(plan_id=self.draft_plan.pk, actor=self.operator)
                    get_user_model().objects.filter(pk=self.operator.pk).update(
                        **{field: True}
                    )
            EmailAddress.objects.filter(user=self.operator).update(verified=False)
            with self.assertRaises(PermissionDenied):
                provision_plan(plan_id=self.draft_plan.pk, actor=self.operator)
            api.assert_not_called()

    def test_failed_provision_audit_rolls_back_attempt_before_provider_request(self):
        with (
            patch("apps.billing.plans.api") as api,
            patch("apps.billing.plans.record_event", side_effect=RuntimeError),
        ):
            with self.assertRaises(RuntimeError):
                provision_plan(plan_id=self.draft_plan.pk, actor=self.operator)
            api.assert_not_called()
        self.draft_plan.refresh_from_db()
        self.assertIsNone(self.draft_plan.provisioning_started_at)

    def test_database_prevents_unbound_published_plan(self):
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                BillingPlan.objects.filter(pk=self.draft_plan.pk).update(published=True)

    def test_admin_is_platform_only_read_only_and_batches_are_rejected(self):
        model_admin = admin.site._registry[BillingPlan]
        request = RequestFactory().post("/admin/billing/billingplan/")
        request.user = self.owner
        self.assertFalse(model_admin.has_view_permission(request))
        request.user = self.operator
        self.assertTrue(model_admin.has_view_permission(request))
        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_delete_permission(request))
        self.assertIn("amount_paise", model_admin.get_readonly_fields(request))
        with (
            patch.object(model_admin, "message_user"),
            patch("apps.billing.admin.provision_plan") as handler,
        ):
            model_admin.create_provider_plan(
                request,
                BillingPlan.objects.filter(pk__in=[self.plan.pk, self.draft_plan.pk]),
            )
            handler.assert_not_called()
        self.client.force_login(self.operator)
        response = self.client.get(reverse("admin:billing_billingplan_changelist"))
        self.assertEqual(response.status_code, 200)

    def test_provision_command_can_create_then_publish_without_exposing_payloads(self):
        output = io.StringIO()
        with (
            patch("apps.billing.plans.api", return_value=self.remote_plan()),
            patch("apps.billing.services.api", return_value=self.remote_plan()),
        ):
            call_command(
                "provision_billing_plan",
                actor=str(self.operator.pk),
                code=self.draft_plan.code,
                publish=True,
                stdout=output,
            )
        self.draft_plan.refresh_from_db()
        self.assertTrue(self.draft_plan.published)
        self.assertEqual(output.getvalue(), "Razorpay plan verified. Published.\n")
