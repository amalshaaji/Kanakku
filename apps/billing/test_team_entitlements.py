import hashlib
import importlib
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

from allauth.account.models import EmailAddress
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connection
from django.test import RequestFactory, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.billing.models import BillingPlan, Subscription
from apps.billing.services import start_checkout, team_usage
from apps.billing.tests import CONFIG, BillingFixtures
from apps.tenants.models import Invitation, Tenant, TenantMembership
from apps.tenants.services import (
    accept_invitation,
    create_invitation,
    revoke_invitation,
)


class TeamFixtures(BillingFixtures):
    def setUp(self):
        super().setUp()
        self.plan.internal_user_limit = 3
        self.plan.owner_admin_only = True
        self.plan.save()
        self.subscription()
        self.request = RequestFactory().get("/tenants/team/")

    def invite(self, email="new-admin@example.test", role="admin"):
        return create_invitation(
            tenant=self.tenant,
            actor=self.owner,
            email=email,
            role=role,
            request=self.request,
        )

    def add_member(self, email, role="admin"):
        user = get_user_model().objects.create_user(email)
        TenantMembership.objects.create(tenant=self.tenant, user=user, role=role)
        return user


@override_settings(**CONFIG, SUBSCRIPTIONS_ENFORCED=True)
class TeamEntitlementTests(TeamFixtures, TestCase):
    def test_approved_plans_keep_invoice_limits_and_configure_seats_and_roles(self):
        for module, function in [
            ("0005_basic_and_pro_plans", "basic_and_pro"),
            ("0007_basic_pro_team_limits", "configure_team_limits"),
        ]:
            migration = importlib.import_module("apps.billing.migrations." + module)
            getattr(migration, function)(apps, SimpleNamespace(connection=connection))
        basic = BillingPlan.objects.get(code="monthly-299-inr-v1-test")
        pro = BillingPlan.objects.get(code="pro-499-inr-v1-test")
        self.assertEqual((basic.internal_user_limit, basic.owner_admin_only), (3, True))
        self.assertEqual((pro.internal_user_limit, pro.owner_admin_only), (10, False))
        self.assertIsNone(basic.monthly_invoice_limit)
        self.assertIsNone(pro.monthly_invoice_limit)

    def test_basic_restricts_roles_and_counts_pending_invites_in_three_seats(self):
        with self.assertRaises(ValidationError):
            self.invite(role="staff")
        self.add_member("admin@example.test")
        self.invite()
        self.assertEqual(
            team_usage(self.tenant), {"active": 2, "pending": 1, "reserved": 3}
        )
        with self.assertRaises(ValidationError):
            self.invite("another@example.test")
        self.assertEqual(Invitation.objects.filter(tenant=self.tenant).count(), 1)

    def test_revocation_and_expiry_release_reserved_slots(self):
        self.add_member("admin@example.test")
        invite = self.invite()
        revoke_invitation(tenant=self.tenant, actor=self.owner, invitation_id=invite.pk)
        self.invite("replacement@example.test")
        Invitation.objects.filter(tenant=self.tenant, revoked_at__isnull=True).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        self.invite("after-expiry@example.test")
        self.assertEqual(team_usage(self.tenant)["reserved"], 3)

    def test_pro_allows_existing_roles_and_up_to_ten_users(self):
        self.plan.internal_user_limit = 10
        self.plan.owner_admin_only = False
        self.plan.save()
        for i in range(8):
            self.add_member(f"staff-{i}@example.test", role="staff")
        self.invite(role="viewer")
        with self.assertRaises(ValidationError):
            self.invite("eleventh@example.test", role="manager")
        self.assertEqual(team_usage(self.tenant)["reserved"], 10)

    def test_seats_exclude_other_tenants_and_inactive_memberships(
        self,
    ):
        user = self.add_member("old@example.test")
        TenantMembership.objects.filter(tenant=self.tenant, user=user).update(
            status="inactive"
        )
        other = Tenant.objects.create(name="Other", slug="seat-other")
        for i in range(4):
            stranger = get_user_model().objects.create_user(f"other-{i}@example.test")
            TenantMembership.objects.create(tenant=other, user=stranger, role="staff")
        self.invite()
        self.invite("third@example.test")
        self.assertEqual(team_usage(self.tenant)["reserved"], 3)

    def test_acceptance_rechecks_plan_roles_after_invitation_was_sent(self):
        with override_settings(SUBSCRIPTIONS_ENFORCED=False):
            invitation = self.invite("staff@example.test", role="staff")
        token = "synthetic-role-change-token"
        invitation.token_hash = hashlib.sha256(token.encode()).hexdigest()
        invitation.save()
        user = get_user_model().objects.create_user("staff@example.test")
        EmailAddress.objects.create(user=user, email=user.email, verified=True)
        self.client.force_login(user)
        response = self.client.post(reverse("tenants:accept_invitation", args=[token]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            TenantMembership.objects.filter(tenant=self.tenant, user=user).exists()
        )
        invitation.refresh_from_db()
        self.assertIsNone(invitation.accepted_at)

    def test_acceptance_rechecks_capacity_after_excess_invite_revoked(
        self,
    ):
        self.add_member("admin@example.test")
        with override_settings(SUBSCRIPTIONS_ENFORCED=False):
            invitation = self.invite("joining@example.test")
            excess = self.invite("excess@example.test")
        token = "synthetic-capacity-token"
        invitation.token_hash = hashlib.sha256(token.encode()).hexdigest()
        invitation.save()
        user = get_user_model().objects.create_user("joining@example.test")
        EmailAddress.objects.create(user=user, email=user.email, verified=True)
        with self.assertRaises(ValidationError):
            accept_invitation(token=token, user=user)
        revoke_invitation(tenant=self.tenant, actor=self.owner, invitation_id=excess.pk)
        member = accept_invitation(token=token, user=user)
        self.assertEqual(member.role, "admin")
        self.assertEqual(team_usage(self.tenant)["reserved"], 3)

    def test_checkout_rejects_incompatible_team_before_provider_creation(
        self,
    ):
        Subscription.objects.filter(tenant=self.tenant).delete()
        self.add_member("viewer@example.test", role="viewer")
        with patch("apps.billing.services.api", return_value=self.remote_plan()) as api:
            with self.assertRaises(ValidationError):
                start_checkout(
                    tenant=self.tenant, actor=self.owner, plan_code=self.plan.code
                )
            api.assert_called_once_with("GET", "plans/plan_Synthetic")
        self.assertFalse(Subscription.objects.filter(tenant=self.tenant).exists())

    def test_enforcement_default_off_preserves_existing_team_access(self):
        self.plan.internal_user_limit = 1
        self.plan.save()
        with override_settings(SUBSCRIPTIONS_ENFORCED=False):
            self.invite(role="staff")
        self.assertEqual(team_usage(self.tenant)["reserved"], 2)

    def test_comparison_labels_undelivered_modules_as_planned(self):
        response = self.client.get(reverse("billing:overview"))
        self.assertContains(response, "Compare Basic and Pro")
        self.assertContains(response, "Planned modules are not available yet")
        self.assertContains(response, "Procurement approvals")
        self.assertContains(response, "department-specific roles planned")


@override_settings(**CONFIG, SUBSCRIPTIONS_ENFORCED=True)
class TeamConcurrencyTests(TeamFixtures, TransactionTestCase):
    def test_concurrent_invitations_cannot_overbook_final_basic_seat(self):
        self.add_member("second-admin@example.test")
        barrier = Barrier(2)

        def invite(index):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                self.invite(f"competing-{index}@example.test")
                return "invited"
            except ValidationError:
                return "limited"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(invite, range(2)))
        self.assertCountEqual(outcomes, ["invited", "limited"])
        self.assertEqual(team_usage(self.tenant)["reserved"], 3)
