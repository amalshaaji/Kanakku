import re

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.tenants.models import Tenant, TenantMembership


class SignupAndEmailVerificationTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()

    def test_signup_requires_email_confirmation_before_login(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "email": "new-owner@example.com",
                "full_name": "New Owner",
                "business_name": "Signup test business",
                "password1": "a-long-and-strong-password-42",
                "password2": "a-long-and-strong-password-42",
            },
        )

        user = get_user_model().objects.get(email="new-owner@example.com")
        email_address = EmailAddress.objects.get(user=user, email=user.email)
        self.assertIn(response.status_code, (200, 302))
        self.assertFalse(email_address.verified)
        self.assertEqual(len(mail.outbox), 1)

        self.client.post(
            reverse("account_login"),
            {"login": user.email, "password": "a-long-and-strong-password-42"},
        )
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_confirmation_get_does_not_verify_but_post_does(self):
        self.client.post(
            reverse("account_signup"),
            {
                "email": "new-owner@example.com",
                "full_name": "New Owner",
                "business_name": "Signup test business",
                "password1": "a-long-and-strong-password-42",
                "password2": "a-long-and-strong-password-42",
            },
        )
        email_address = EmailAddress.objects.get(email="new-owner@example.com")
        match = re.search(r"/accounts/confirm-email/([^/\s]+)", mail.outbox[0].body)
        self.assertIsNotNone(match)
        confirm_url = reverse("account_confirm_email", kwargs={"key": match.group(1)})

        response = self.client.get(confirm_url)
        self.assertEqual(response.status_code, 200)
        email_address.refresh_from_db()
        self.assertFalse(email_address.verified)

        response = self.client.post(confirm_url)
        self.assertIn(response.status_code, (200, 302))
        email_address.refresh_from_db()
        self.assertTrue(email_address.verified)


class LoginAndPasswordResetTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()

    def create_verified_user(self, email="owner@example.com"):
        user = get_user_model().objects.create_user(
            email, password="a-long-and-strong-password-42"
        )
        EmailAddress.objects.create(
            user=user, email=user.email, primary=True, verified=True
        )
        return user

    def test_allauth_login_and_post_logout(self):
        user = self.create_verified_user()
        tenant = Tenant.objects.create(name="Northwind", slug="northwind")
        TenantMembership.objects.create(
            tenant=tenant, user=user, role=TenantMembership.Role.OWNER
        )

        response = self.client.post(
            reverse("account_login"),
            {"login": user.email, "password": "a-long-and-strong-password-42"},
        )
        self.assertRedirects(
            response, reverse("billing:after_login"), fetch_redirect_response=False
        )
        self.assertRedirects(
            self.client.get(reverse("billing:after_login")), reverse("billing:choose")
        )
        self.assertIn("_auth_user_id", self.client.session)

        response = self.client.post(reverse("account_logout"))
        self.assertIn(response.status_code, (200, 302))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_explicit_safe_destination_is_preserved_after_login(self):
        user = self.create_verified_user()
        response = self.client.post(
            reverse("account_login"),
            {
                "login": user.email,
                "password": "a-long-and-strong-password-42",
                "next": reverse("account_email"),
            },
        )
        self.assertRedirects(response, reverse("account_email"))

    def test_external_login_destination_cannot_bypass_safe_default(self):
        user = self.create_verified_user()
        response = self.client.post(
            reverse("account_login"),
            {
                "login": user.email,
                "password": "a-long-and-strong-password-42",
                "next": "https://evil.example/redirect",
            },
        )
        self.assertEqual(response.url, reverse("billing:after_login"))

    def test_password_reset_email_can_change_password(self):
        user = self.create_verified_user()
        response = self.client.post(
            reverse("account_reset_password"), {"email": user.email}
        )
        self.assertIn(response.status_code, (200, 302))
        self.assertEqual(len(mail.outbox), 1)

        reset_match = re.search(
            r"http://testserver(?P<path>/accounts/password/reset/key/[^\s]+)",
            mail.outbox[0].body,
        )
        self.assertIsNotNone(reset_match)
        reset_path = reset_match.group("path").rstrip(".,)")
        response = self.client.get(reset_path, follow=True)
        self.assertEqual(response.status_code, 200)
        reset_form_path = response.wsgi_request.path
        response = self.client.post(
            reset_form_path,
            {
                "password1": "a-different-strong-password-73",
                "password2": "a-different-strong-password-73",
            },
        )
        self.assertIn(response.status_code, (200, 302))
        user.refresh_from_db()
        self.assertTrue(user.check_password("a-different-strong-password-73"))
        self.assertFalse(user.check_password("a-long-and-strong-password-42"))

    def request_reset_path(self, user):
        mail.outbox.clear()
        response = self.client.post(
            reverse("account_reset_password"), {"email": user.email}
        )
        self.assertIn(response.status_code, (200, 302))
        self.assertEqual(len(mail.outbox), 1)
        match = re.search(
            r"http://testserver(?P<path>/accounts/password/reset/key/[^\s]+)",
            mail.outbox[0].body,
        )
        self.assertIsNotNone(match)
        return match.group("path").rstrip(".,)")

    def test_signed_in_account_can_open_its_fresh_reset_link_repeatedly(self):
        user = self.create_verified_user()
        self.client.force_login(user)
        path = self.request_reset_path(user)
        for _ in range(2):
            response = self.client.get(path, follow=True)
            self.assertEqual(response.context["action_url"], response.wsgi_request.path)
            self.assertContains(response, 'name="password1"')
            self.assertNotContains(response, "Bad Token")
        user.refresh_from_db()
        self.assertTrue(user.check_password("a-long-and-strong-password-42"))

    def test_sanitized_reset_url_needs_original_browser_session(self):
        user = self.create_verified_user()
        path = self.request_reset_path(user)
        response = self.client.get(path, follow=True)
        form_path = response.wsgi_request.path
        self.assertIn("-set-password/", form_path)
        other_browser = Client()
        self.assertContains(other_browser.get(form_path), "Bad Token")
        # The original email link still works in a fresh browser; merely
        # opening it does not consume or weaken the single-use reset token.
        self.assertContains(other_browser.get(path, follow=True), 'name="password1"')

    def test_signed_in_account_can_submit_reset_then_old_link_is_rejected(self):
        user = self.create_verified_user()
        self.client.post(
            reverse("account_login"),
            {"login": user.email, "password": "a-long-and-strong-password-42"},
        )
        path = self.request_reset_path(user)
        response = self.client.get(path, follow=True)
        response = self.client.post(
            response.context["action_url"],
            {
                "password1": "a-different-strong-password-73",
                "password2": "a-different-strong-password-73",
            },
            follow=True,
        )
        self.assertEqual(
            response.wsgi_request.path,
            reverse("account_reset_password_from_key_done"),
        )
        self.assertNotContains(response, "Bad Token")
        user.refresh_from_db()
        self.assertTrue(user.check_password("a-different-strong-password-73"))
        self.assertContains(self.client.get(path, follow=True), "Bad Token")

    def test_signing_in_after_requesting_reset_invalidates_the_old_link(self):
        user = self.create_verified_user()
        path = self.request_reset_path(user)
        self.client.force_login(user)
        response = self.client.get(path, follow=True)
        self.assertContains(response, "Bad Token")
        self.assertNotContains(response, 'name="password1"')
        user.refresh_from_db()
        self.assertTrue(user.check_password("a-long-and-strong-password-42"))


class AuthenticationRateLimitTests(TestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    @override_settings(
        ACCOUNT_RATE_LIMITS={"login": "10/m/ip", "login_failed": "1/5m/key"}
    )
    def test_failed_login_attempts_are_throttled_by_email(self):
        get_user_model().objects.create_user(
            "owner@example.com", password="a-long-and-strong-password-42"
        )
        credentials = {"login": "owner@example.com", "password": "wrong-password"}

        first_response = self.client.post(reverse("account_login"), credentials)
        second_response = self.client.post(reverse("account_login"), credentials)

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        self.assertContains(
            second_response, "Too many failed login attempts. Try again later."
        )
        self.assertNotIn("_auth_user_id", self.client.session)
