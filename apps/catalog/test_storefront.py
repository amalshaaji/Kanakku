from django.test import Client, TestCase
from django.urls import reverse

from apps.catalog.models import CatalogItem, StorefrontOrder
from apps.sales.test_workflow import FinancialFixtures
from apps.tenants.models import Tenant


class StorefrontTests(FinancialFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.product = CatalogItem.objects.create(
            tenant=self.tenant,
            created_by=self.owner,
            kind="product",
            name="Published chair",
            description="Oak finish",
            price="299.125",
        )
        self.url = reverse("public_store", args=[self.tenant.slug])

    def publish(self, item, action="publish"):
        return self.client.post(
            reverse("catalog:publish", args=[item.pk]), {"action": action}
        )

    def test_store_only_shows_public_products_in_an_active_workspace(self):
        visitor = Client()
        self.assertEqual(visitor.get(self.url).status_code, 404)
        self.publish(self.product)
        CatalogItem.objects.create(
            tenant=self.tenant,
            created_by=self.owner,
            kind="product",
            name="Hidden chair",
            price="1",
        )
        other = Tenant.objects.create(name="Other store", slug="other")
        foreign = CatalogItem.objects.create(
            tenant=other,
            created_by=self.owner,
            kind="product",
            name="Foreign chair",
            price="2",
            storefront_published=True,
        )
        self.assertEqual(self.publish(foreign).status_code, 404)
        response = visitor.get(self.url)
        self.assertContains(response, "Published chair")
        self.assertContains(response, "299.125")
        self.assertNotContains(response, "Hidden chair")
        self.assertNotContains(response, "Foreign chair")
        self.tenant.status = Tenant.Status.SUSPENDED
        self.tenant.save(update_fields=["status"])
        self.assertEqual(visitor.get(self.url).status_code, 404)

    def test_services_are_ineligible_and_archiving_revokes_publication(self):
        self.publish(self.item)
        self.item.refresh_from_db()
        self.assertFalse(self.item.storefront_published)
        self.publish(self.product)
        archive = reverse("catalog:set_active", args=[self.product.pk, "false"])
        self.client.post(archive)
        self.product.refresh_from_db()
        self.assertFalse(self.product.storefront_published)
        self.assertEqual(Client().get(self.url).status_code, 404)

    def test_unpublishing_removes_product(self):
        self.publish(self.product)
        self.assertContains(Client().get(self.url), self.product.name)
        self.publish(self.product, "unpublish")
        self.assertEqual(Client().get(self.url).status_code, 404)

    def test_checkout_rechecks_prices_and_records_one_pending_order(self):
        self.publish(self.product)
        visitor = Client()
        cart = reverse("storefront_cart", args=[self.tenant.slug])
        change = reverse(
            "storefront_cart_item", args=[self.tenant.slug, self.product.pk]
        )
        self.assertRedirects(visitor.post(change, {"action": "add"}), cart)
        self.assertRedirects(
            visitor.post(change, {"action": "update", "quantity": 3}), cart
        )
        payload = {
            "name": "Example shopper",
            "email": "shopper@example.test",
            "phone": "+919876543210",
            "address": "12 Sample Street",
            "checkout": visitor.get(cart).context["token"],
        }
        self.product.price = "300.00"
        self.product.save(update_fields=["price"])
        response = visitor.post(cart, payload)
        self.assertContains(response, "Your cart changed")
        self.assertFalse(StorefrontOrder.objects.exists())
        payload["checkout"] = response.context["token"]
        self.assertContains(visitor.post(cart, payload), "Order received")
        self.assertContains(visitor.post(cart, payload), "Order received")
        order = StorefrontOrder.objects.get()
        self.assertEqual(order.status, "pending")
        self.assertEqual(order.subtotal, 900)
        self.assertEqual(order.lines.get().quantity, 3)
        detail = reverse("catalog:order_detail", args=[order.pk])
        self.assertContains(self.client.get(detail), "12 Sample Street")
        self.assertEqual(visitor.get(detail).status_code, 302)

    def test_unpublished_product_blocks_checkout(self):
        self.publish(self.product)
        visitor = Client()
        cart = reverse("storefront_cart", args=[self.tenant.slug])
        change = reverse(
            "storefront_cart_item", args=[self.tenant.slug, self.product.pk]
        )
        visitor.post(change, {"action": "add"})
        token = visitor.get(cart).context["token"]
        self.publish(self.product, "unpublish")
        response = visitor.post(
            cart,
            {
                "name": "Example shopper",
                "email": "shopper@example.test",
                "phone": "+919876543210",
                "address": "12 Sample Street",
                "checkout": token,
            },
        )
        self.assertContains(response, "This product is no longer available")
        self.assertFalse(StorefrontOrder.objects.exists())
