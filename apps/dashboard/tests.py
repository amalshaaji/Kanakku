from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.tenants.models import Tenant, TenantMembership


class DashboardAccessTests(TestCase):
    def test_home_page_is_public(self):
        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)

    def test_signed_in_home_redirects_to_dashboard(self):
        user = get_user_model().objects.create_user("home-owner@example.test")
        self.client.force_login(user)
        response = self.client.get(reverse("home"))
        self.assertRedirects(
            response, reverse("dashboard:index"), fetch_redirect_response=False
        )

    def test_dashboard_redirects_anonymous_user_to_login(self):
        response = self.client.get(reverse("dashboard:index"))

        self.assertRedirects(
            response,
            f"{reverse('account_login')}?next={reverse('dashboard:index')}",
        )

    def test_authenticated_user_can_open_dashboard(self):
        user = get_user_model().objects.create_user(
            "owner@example.com", password="correct-horse"
        )
        tenant = Tenant.objects.create(name="Northwind", slug="northwind")
        TenantMembership.objects.create(
            tenant=tenant, user=user, role=TenantMembership.Role.OWNER
        )
        self.assertTrue(
            self.client.login(email="owner@example.com", password="correct-horse")
        )

        response = self.client.get(reverse("dashboard:index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Northwind")
        self.assertContains(response, 'href="#main-content">Skip to main content')
        self.assertContains(response, 'aria-label="Workspace navigation"')
        self.assertContains(response, 'aria-label="Breadcrumb"')
        self.assertContains(response, "0 active customers")
        self.assertContains(response, f'href="{reverse("customers:list")}"')
        self.assertContains(response, "0 active products and services")
        self.assertContains(response, f'href="{reverse("catalog:list")}"')

    def test_authenticated_user_without_business_is_sent_to_setup(self):
        get_user_model().objects.create_user(
            "new-owner@example.com", password="correct-horse"
        )
        self.assertTrue(
            self.client.login(email="new-owner@example.com", password="correct-horse")
        )

        response = self.client.get(reverse("dashboard:index"))

        self.assertRedirects(response, reverse("tenants:create"))
