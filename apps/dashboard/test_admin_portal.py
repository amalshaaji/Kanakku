from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.tenants.models import Tenant, TenantMembership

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

    def test_anonymous_users_must_sign_in_before_entering_portal(self):
        for view in (*self.protected_views, "admin_portal:signup"):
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
        for view in (
            *self.protected_views,
            "admin_portal:login",
            "admin_portal:signup",
        ):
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
        for view in (*self.protected_views, "admin_portal:signup"):
            with self.subTest(view=view):
                response = self.client.get(reverse(view))
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("account_email"), response.url)

    def test_verified_staff_can_enter_portal_without_authenticator(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("admin_portal:dashboard"))
        self.assertContains(response, "Admin dashboard")
        self.assertNotContains(response, "Total workspaces")
        self.assertNotContains(response, "/accounts/2fa/")
        self.assertRedirects(
            self.client.get(reverse("admin_portal:continue")),
            reverse("admin:index"),
            fetch_redirect_response=False,
        )

    def test_superuser_sees_empty_platform_overview_in_both_dashboards(self):
        self.staff.is_superuser = True
        self.staff.save(update_fields=["is_superuser"])
        self.client.force_login(self.staff)
        for view in ("admin_portal:dashboard", "admin:index"):
            with self.subTest(view=view):
                response = self.client.get(reverse(view))
                self.assertContains(
                    response, "<dt>Total workspaces</dt><dd>0</dd>", html=True
                )
                self.assertContains(response, "platform-admin.css")

    def test_admin_sign_in_returns_directly_to_portal(self):
        portal = reverse("admin_portal:dashboard")
        response = self.client.post(
            reverse("admin_portal:login"),
            {"login": self.staff.email, "password": PASSWORD, "next": portal},
        )
        self.assertRedirects(response, portal)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.staff.pk))

    def test_admin_sign_in_rejects_business_user_credentials(self):
        owner = get_user_model().objects.create_user(
            "portal-owner@example.test", password=PASSWORD
        )
        EmailAddress.objects.create(user=owner, email=owner.email, verified=True)
        response = self.client.post(
            reverse("admin_portal:login"),
            {"login": owner.email, "password": PASSWORD},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_admin_sign_in_page_describes_email_and_password(self):
        response = self.client.get(reverse("admin_portal:login"))
        self.assertContains(response, "administrator email and password")
        self.assertNotContains(response, "Two-factor verification")

    def test_staff_default_sign_in_destination_is_portal(self):
        self.client.force_login(self.staff)
        self.assertRedirects(
            self.client.get(reverse("billing:after_login")),
            reverse("admin_portal:dashboard"),
            fetch_redirect_response=False,
        )
        self.assertContains(
            self.client.get(reverse("admin_portal:dashboard")), "Admin dashboard"
        )

    def test_signed_in_staff_are_sent_from_sign_in_to_portal(self):
        self.client.force_login(self.staff)
        self.assertRedirects(
            self.client.get(reverse("admin_portal:login")),
            reverse("admin_portal:dashboard"),
            fetch_redirect_response=False,
        )

    def test_staff_cannot_provision_other_administrators(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse("admin_portal:signup"),
            {
                "email": "new-staff@example.test",
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            get_user_model().objects.filter(email="new-staff@example.test").exists()
        )
