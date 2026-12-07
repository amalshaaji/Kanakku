import time

from allauth.account.models import EmailAddress
from allauth.mfa.totp.internal.auth import TOTP, format_hotp_value, hotp_value
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.accounts.security import ADMIN_MFA_SESSION_KEY
from apps.tenants.models import Tenant, TenantMembership

SECRET = "JBSWY3DPEHPK3PXP"  # Disposable test authenticator only.
PASSWORD = "portal-test-password-123!"


class AdminPortalAccessTests(TestCase):
    protected_views = ("admin_portal:dashboard", "admin_portal:continue")

    def setUp(self):
        cache.clear()
        self.staff = get_user_model().objects.create_user(
            "portal-staff@example.test", password=PASSWORD, is_staff=True
        )
        self.email = EmailAddress.objects.create(
            user=self.staff, email=self.staff.email, verified=True, primary=True
        )

    def code(self):
        return format_hotp_value(hotp_value(SECRET, int(time.time()) // 30))

    def test_anonymous_users_must_sign_in_before_entering_portal(self):
        for view in self.protected_views:
            with self.subTest(view=view):
                path = reverse(view)
                self.assertRedirects(
                    self.client.get(path),
                    f"{reverse('admin_portal:login')}?next={path}",
                    fetch_redirect_response=False,
                )

    def test_customer_workspace_owners_cannot_enter_admin_portal(self):
        owner = get_user_model().objects.create_user("portal-owner@example.test")
        tenant = Tenant.objects.create(name="Portal test", slug="portal-test")
        TenantMembership.objects.create(
            tenant=tenant, user=owner, role=TenantMembership.Role.OWNER
        )
        self.client.force_login(owner)
        for view in (*self.protected_views, "admin_portal:login"):
            with self.subTest(view=view):
                self.assertEqual(self.client.get(reverse(view)).status_code, 403)

    def test_inactive_staff_cannot_enter_portal(self):
        self.staff.is_active = False
        self.staff.save(update_fields=["is_active"])
        self.client.force_login(self.staff)
        for view in self.protected_views:
            with self.subTest(view=view):
                response = self.client.get(reverse(view))
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("admin_portal:login"), response.url)

    def test_staff_must_verify_email_before_entering_portal(self):
        self.email.verified = False
        self.email.save(update_fields=["verified"])
        self.client.force_login(self.staff)
        for view in self.protected_views:
            with self.subTest(view=view):
                response = self.client.get(reverse(view))
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("account_email"), response.url)

    def test_staff_must_enroll_and_complete_mfa_before_entering_portal(self):
        self.client.force_login(self.staff)
        for view in self.protected_views:
            with self.subTest(view=view, stage="enrollment"):
                response = self.client.get(reverse(view))
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("mfa_activate_totp"), response.url)
        TOTP.activate(self.staff, SECRET)
        for view in self.protected_views:
            with self.subTest(view=view, stage="challenge"):
                response = self.client.get(reverse(view))
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("mfa_reauthenticate"), response.url)

    def test_admin_sign_in_returns_to_portal_only_after_mfa(self):
        TOTP.activate(self.staff, SECRET)
        portal = reverse("admin_portal:dashboard")
        response = self.client.post(
            reverse("account_login"),
            {"login": self.staff.email, "password": PASSWORD, "next": portal},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("mfa_authenticate"), response.url)
        self.assertNotIn("_auth_user_id", self.client.session)
        response = self.client.post(reverse("mfa_authenticate"), {"code": self.code()})
        self.assertRedirects(response, portal)
        self.assertContains(self.client.get(portal), "Admin dashboard")
        self.assertRedirects(
            self.client.get(reverse("admin_portal:continue")),
            reverse("admin:index"),
            fetch_redirect_response=False,
        )
        session = self.client.session
        session[ADMIN_MFA_SESSION_KEY]["at"] = time.time() - 1000
        session.save()
        for view in self.protected_views:
            with self.subTest(view=view, stage="expired"):
                response = self.client.get(reverse(view))
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("mfa_reauthenticate"), response.url)

    def test_admin_sign_in_link_targets_portal(self):
        response = self.client.get(reverse("admin_portal:login"))
        self.assertContains(
            response,
            f'href="{reverse("admin:login")}?next={reverse("admin_portal:dashboard")}"',
        )

    def test_staff_default_sign_in_destination_is_protected_portal(self):
        self.client.force_login(self.staff)
        self.assertRedirects(
            self.client.get(reverse("billing:after_login")),
            reverse("admin_portal:dashboard"),
            fetch_redirect_response=False,
        )
        response = self.client.get(reverse("admin_portal:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("mfa_activate_totp"), response.url)

    def test_signed_in_staff_are_sent_from_sign_in_to_protected_portal(self):
        self.client.force_login(self.staff)
        self.assertRedirects(
            self.client.get(reverse("admin_portal:login")),
            reverse("admin_portal:dashboard"),
            fetch_redirect_response=False,
        )
