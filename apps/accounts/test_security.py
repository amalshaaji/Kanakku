from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.urls import Resolver404, resolve, reverse

from apps.audit.models import AuditEvent

PASSWORD = "test-password-123!"


class RemovedAuthenticatorRoutesTests(SimpleTestCase):
    def test_authenticator_and_recovery_endpoints_are_unavailable(self):
        for suffix in (
            "",
            "authenticate/",
            "reauthenticate/",
            "totp/activate/",
            "totp/deactivate/",
            "recovery-codes/",
            "recovery-codes/generate/",
        ):
            with self.subTest(suffix=suffix), self.assertRaises(Resolver404):
                resolve(f"/accounts/2fa/{suffix}")


class AdminSecurityTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_superuser(
            "admin@example.com", PASSWORD
        )
        self.email = EmailAddress.objects.create(
            user=self.user, email=self.user.email, verified=True, primary=True
        )
        self.client.force_login(self.user)

    def test_verified_admin_can_enter_with_password_only_session(self):
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        event = AuditEvent.objects.get(action="platform_admin.access")
        self.assertEqual(event.actor_id, self.user.pk)
        self.assertEqual(event.metadata["view"], "admin:index")
        self.assertIsNone(event.tenant_id)
        self.assertEqual(event.correlation_id, response["X-Request-ID"])

    def test_platform_overview_remains_superuser_only(self):
        url = reverse("admin:index")
        self.assertContains(self.client.get(url), "Platform overview")
        get_user_model().objects.filter(pk=self.user.pk).update(is_superuser=False)
        response = self.client.get(url)
        self.assertNotContains(response, "Platform overview")
        self.assertNotIn("platform_workspaces", response.context)

    def test_password_login_completes_without_authenticator_challenge(self):
        self.client.logout()
        response = self.client.post(
            reverse("account_login"),
            {"login": self.user.email, "password": PASSWORD},
        )
        self.assertRedirects(
            response, reverse("billing:after_login"), fetch_redirect_response=False
        )
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 200)

    def test_invalid_password_does_not_authenticate(self):
        self.client.logout()
        response = self.client.post(
            reverse("account_login"),
            {"login": self.user.email, "password": "incorrect-password"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_unverified_admin_email_is_denied(self):
        self.email.verified = False
        self.email.save(update_fields=["verified"])
        response = self.client.get(reverse("admin:index"))
        self.assertIn(reverse("account_email"), response.url)
        self.assertFalse(
            AuditEvent.objects.filter(action="platform_admin.access").exists()
        )

    def test_inactive_admin_is_denied(self):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response.url)
        self.assertFalse(
            AuditEvent.objects.filter(action="platform_admin.access").exists()
        )

    def test_admin_logout_preserves_actor_in_audit_after_session_is_cleared(self):
        response = self.client.post(reverse("admin:logout"))
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)
        event = AuditEvent.objects.get(action="platform_admin.access")
        self.assertEqual(event.actor_id, self.user.pk)
        self.assertEqual(event.metadata["view"], "admin:logout")

    def test_nonstaff_and_anonymous_users_cannot_use_admin_password_form(self):
        self.client.logout()
        response = self.client.post(
            reverse("admin:login"),
            {"username": self.user.email, "password": PASSWORD},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("account_login"), response.url)
        ordinary = get_user_model().objects.create_user("ordinary@example.com")
        self.client.force_login(ordinary)
        self.assertEqual(self.client.get(reverse("admin:login")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)

    def test_account_and_authenticated_responses_remain_private(self):
        response = self.client.get(reverse("account_email"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        response = self.client.get(reverse("home"))
        self.assertIn("private", response["Cache-Control"])
        self.client.logout()
        response = self.client.get(reverse("account_login"))
        self.assertIn("no-store", response["Cache-Control"])
