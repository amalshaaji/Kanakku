from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.billing.models import BillingPlan, PlanSelection, Subscription
from apps.billing.services import select_plan, start_checkout
from apps.billing.tests import CONFIG, BillingFixtures
from apps.tenants.models import Tenant


@override_settings(**CONFIG)
class PlanChoiceTests(BillingFixtures, TestCase):
    def test_default_owner_landing_shows_plan_choice_with_supplied_logos(self):
        for name, price in [("Basic", 29900), ("Pro", 49900)]:
            BillingPlan.objects.create(
                code=f"{name.lower()}-logo-test",
                name=name,
                amount_paise=price,
                billing_cycles=12,
                visible=True,
            )
        BillingPlan.objects.create(
            code="legacy-monthly-test",
            name="Legacy Monthly",
            amount_paise=99900,
            billing_cycles=12,
            visible=True,
        )
        self.assertRedirects(
            self.client.get(reverse("billing:after_login")), reverse("billing:choose")
        )
        response = self.client.get(reverse("billing:choose"))
        self.assertContains(response, "Choose your plan")
        self.assertContains(response, "brand/kanakku-basic-logo.svg")
        self.assertContains(response, "brand/kanakku-pro-logo.svg")
        self.assertContains(response, "₹299.00")
        self.assertContains(response, "₹499.00")
        self.assertContains(response, "Choose Basic")
        self.assertContains(response, "Choose Pro")
        self.assertContains(response, "Payments are unavailable for this plan.")
        self.assertNotContains(response, "Choose Legacy Monthly")
        self.assertFalse(PlanSelection.objects.exists())
        self.assertFalse(Subscription.objects.exists())

    def test_no_business_goes_to_setup_and_non_owners_go_to_dashboard(self):
        stranger = get_user_model().objects.create_user("new-plan-owner@example.test")
        self.client.force_login(stranger)
        self.assertRedirects(
            self.client.get(reverse("billing:after_login")), reverse("tenants:create")
        )
        self.client.force_login(self.owner)
        for role in ["admin", "manager", "staff", "viewer"]:
            self.membership.role = role
            self.membership.save()
            self.assertRedirects(
                self.client.get(reverse("billing:after_login")),
                reverse("dashboard:index"),
            )
            self.assertEqual(
                self.client.get(reverse("billing:choose")).status_code, 403
            )

    def test_selection_is_idempotent_audited_and_does_not_grant_paid_access(self):
        for _ in range(2):
            response = self.client.post(
                reverse("billing:select"),
                {"plan": self.plan.code, "amount_paise": "1", "status": "active"},
            )
            self.assertRedirects(response, reverse("billing:review"))
        selection = PlanSelection.objects.get(tenant=self.tenant)
        self.assertEqual(selection.plan, self.plan)
        self.assertEqual(selection.selected_by, self.owner)
        self.assertFalse(Subscription.objects.exists())
        self.assertEqual(
            AuditEvent.objects.filter(action="billing.plan_selected").count(), 1
        )
        self.assertEqual(selection.plan.amount_paise, 49900)

    def test_other_tenant_selection_is_not_read_or_changed(self):
        other = Tenant.objects.create(name="Other", slug="other-choice")
        PlanSelection.objects.create(
            tenant=other, plan=self.plan, selected_by=self.owner
        )
        self.assertRedirects(
            self.client.get(reverse("billing:review")), reverse("billing:choose")
        )
        self.client.post(
            reverse("billing:select"), {"plan": self.plan.code, "tenant": str(other.pk)}
        )
        self.assertEqual(PlanSelection.objects.filter(tenant=self.tenant).count(), 1)
        self.assertEqual(PlanSelection.objects.filter(tenant=other).count(), 1)

    def test_selection_requires_owner_post_csrf_and_current_membership(self):
        self.assertEqual(self.client.get(reverse("billing:select")).status_code, 405)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.owner)
        self.assertEqual(
            csrf.post(reverse("billing:select"), {"plan": self.plan.code}).status_code,
            403,
        )
        self.membership.status = "inactive"
        self.membership.save()
        with self.assertRaises(PermissionDenied):
            select_plan(tenant=self.tenant, actor=self.owner, plan_code=self.plan.code)
        self.assertFalse(PlanSelection.objects.exists())

    def test_unlisted_or_wrong_mode_plans_cannot_be_selected(self):
        self.plan.published = False
        self.plan.visible = False
        self.plan.save()
        with self.assertRaises(Http404):
            select_plan(tenant=self.tenant, actor=self.owner, plan_code=self.plan.code)
        self.plan.visible = True
        self.plan.mode = "live"
        self.plan.save()
        with self.assertRaises(Http404):
            select_plan(tenant=self.tenant, actor=self.owner, plan_code=self.plan.code)

    def test_changed_choice_is_saved_but_existing_subscription_cannot_be_replaced(self):
        selection = select_plan(
            tenant=self.tenant, actor=self.owner, plan_code=self.plan.code
        )
        basic = BillingPlan.objects.create(
            code="basic-choice",
            name="Basic",
            amount_paise=29900,
            billing_cycles=12,
            visible=True,
        )
        select_plan(tenant=self.tenant, actor=self.owner, plan_code=basic.code)
        selection.refresh_from_db()
        self.assertEqual(selection.plan, basic)
        self.subscription()
        with self.assertRaises(ValidationError):
            select_plan(tenant=self.tenant, actor=self.owner, plan_code=basic.code)
        self.assertRedirects(
            self.client.get(reverse("billing:choose")), reverse("billing:review")
        )

    def test_unpublished_plan_can_be_reviewed_without_provider_io(self):
        self.plan.published = False
        self.plan.visible = True
        self.plan.save()
        select_plan(tenant=self.tenant, actor=self.owner, plan_code=self.plan.code)
        with patch("apps.billing.services.api") as api:
            response = self.client.get(
                reverse("billing:review"), {"payment": "success"}
            )
            api.assert_not_called()
        self.assertContains(response, "Razorpay checkout is not enabled")
        self.assertFalse(response.context["can_checkout"])
        self.assertFalse(Subscription.objects.exists())

    def test_checkout_uses_selected_plan_and_ignores_browser_price(self):
        select_plan(tenant=self.tenant, actor=self.owner, plan_code=self.plan.code)
        with patch(
            "apps.billing.views.start_checkout",
            return_value="https://rzp.io/i/Synthetic",
        ) as handler:
            bad = self.client.post(reverse("billing:checkout"), {"plan": "different"})
            self.assertEqual(bad.status_code, 400)
            handler.assert_not_called()
            response = self.client.post(
                reverse("billing:checkout"),
                {"plan": self.plan.code, "amount_paise": "1"},
            )
            self.assertEqual(response.url, "https://rzp.io/i/Synthetic")
            self.assertTrue(handler.call_args.kwargs["require_selection"])

    def test_published_configured_plan_offers_razorpay_after_review(self):
        select_plan(tenant=self.tenant, actor=self.owner, plan_code=self.plan.code)
        with patch("apps.billing.services.api") as api:
            response = self.client.get(reverse("billing:review"))
            api.assert_not_called()
        self.assertTrue(response.context["can_checkout"])
        self.assertContains(response, "Continue to Razorpay")
        self.assertContains(response, "₹499.00")

    def test_saved_test_plan_never_offers_live_checkout(self):
        select_plan(tenant=self.tenant, actor=self.owner, plan_code=self.plan.code)
        with override_settings(
            RAZORPAY_MODE="live", RAZORPAY_KEY_ID="rzp_live_synthetic"
        ):
            response = self.client.get(reverse("billing:review"))
        self.assertFalse(response.context["can_checkout"])
        self.assertContains(response, "different billing environment")
        self.assertContains(response, "Test billing")

    def test_changed_selection_cannot_race_into_provider_subscription_creation(self):
        with patch("apps.billing.services.api", return_value=self.remote_plan()) as api:
            with self.assertRaises(ValidationError):
                start_checkout(
                    tenant=self.tenant,
                    actor=self.owner,
                    plan_code=self.plan.code,
                    require_selection=True,
                )
            api.assert_called_once_with("GET", "plans/plan_Synthetic")
        self.assertFalse(Subscription.objects.exists())

    def test_active_subscriber_lands_on_dashboard_and_pending_subscriber_on_review(
        self,
    ):
        subscription = self.subscription()
        self.assertRedirects(
            self.client.get(reverse("billing:after_login")), reverse("dashboard:index")
        )
        subscription.status = "created"
        subscription.save()
        self.assertRedirects(
            self.client.get(reverse("billing:after_login")), reverse("billing:review")
        )

    def test_selection_audit_failure_rolls_back_preference(self):
        with patch("apps.billing.services.record_event", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                select_plan(
                    tenant=self.tenant, actor=self.owner, plan_code=self.plan.code
                )
        self.assertFalse(PlanSelection.objects.exists())
