from django.test import Client, TestCase
from django.urls import reverse

from apps.catalog.models import (
    StorefrontCOD,
    StorefrontOrder,
    StorefrontOrderLine,
    StorefrontShipment,
)
from apps.catalog.tracking import tracking_path
from apps.inventory.models import StockBalance, StockMovement
from apps.inventory.test_dispatches import DispatchFixtures


class StorefrontFulfilmentTests(DispatchFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.customer.email = "buyer@example.test"
        self.customer.save(update_fields=["email"])
        self.order = StorefrontOrder.objects.create(
            tenant=self.tenant,
            name="Buyer",
            email=self.customer.email,
            phone="+919876543210",
            address=self.customer.billing_address,
            currency="INR",
            subtotal=10,
        )
        StorefrontOrderLine.objects.create(
            order=self.order,
            item=self.product,
            name=self.product.name,
            unit="pcs",
            quantity=2,
            unit_price=5,
        )
        self.action = reverse("catalog:order_action", args=[self.order.pk])

    def confirm(self):
        self.client.post(self.action, {"action": "confirm", "warehouse": self.wh.pk})
        self.order.refresh_from_db()

    def test_confirm_and_dispatch_post_stock_once(self):
        self.confirm()
        self.assertEqual(self.order.status, "confirmed")
        self.assertEqual(StockBalance.objects.get(item=self.product).quantity, 12)
        invoice = self.issue(
            self.draft(
                lines=[
                    self.line(item_id=self.product.pk, quantity="2", unit_price="5"),
                ]
            )
        )
        payload = {
            "action": "dispatch",
            "invoice_number": invoice.number,
            "goods_dispatched": "on",
        }
        self.client.post(self.action, payload)
        self.client.post(self.action, payload)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "dispatched")
        self.assertEqual(self.order.dispatch.invoice, invoice)
        self.assertEqual(StockBalance.objects.get(item=self.product).quantity, 10)
        self.assertEqual(StockMovement.objects.filter(kind="dispatch").count(), 1)
        response = self.client.get(
            reverse("catalog:order_detail", args=[self.order.pk])
        )
        self.assertContains(response, "Open stock dispatch")

    def test_short_stock_blocks_confirmation_and_pending_order_can_be_rejected(self):
        self.order.lines.update(quantity=13)
        self.confirm()
        self.assertEqual(self.order.status, "pending")
        self.client.post(self.action, {"action": "reject"})
        self.confirm()
        self.assertEqual(self.order.status, "rejected")
        self.assertEqual(StockBalance.objects.get(item=self.product).quantity, 12)

    def test_private_tracking_shows_courier_without_customer_details(self):
        path = tracking_path(self.order)
        visitor = Client()
        self.assertContains(visitor.get(path), "Pending")
        self.assertEqual(
            visitor.get(path.replace("/track/", "/track/x")).status_code, 404
        )
        action = reverse("catalog:order_tracking_update", args=[self.order.pk])
        data = {
            "courier": "Test Courier",
            "tracking_number": "TEST-123",
            "status": "shipped",
        }
        self.client.post(action, data)
        self.assertFalse(StorefrontShipment.objects.exists())
        self.confirm()
        invoice = self.issue(
            self.draft(
                lines=[
                    self.line(item_id=self.product.pk, quantity="2", unit_price="5"),
                ]
            )
        )
        self.client.post(
            self.action,
            {
                "action": "dispatch",
                "invoice_number": invoice.number,
                "goods_dispatched": "on",
            },
        )
        for status in ("shipped", "delivered", "returned"):
            self.client.post(action, {**data, "status": status})
            self.assertEqual(StorefrontShipment.objects.get().status, status)
            self.assertContains(visitor.get(path), status.capitalize())
        self.client.post(action, data)
        self.assertEqual(StorefrontShipment.objects.get().status, "returned")
        response = visitor.get(path)
        self.assertContains(response, "TEST-123")
        self.assertNotContains(response, self.order.email)
        self.assertNotContains(response, self.order.address)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(StockBalance.objects.get(item=self.product).quantity, 10)

    def test_storefront_checkout_to_cod_reconciliation(self):
        self.client.post(
            reverse("catalog:publish", args=[self.product.pk]), {"action": "publish"}
        )
        visitor = Client()
        shop = reverse("public_store", args=[self.tenant.slug])
        self.assertContains(visitor.get(shop), self.product.name)
        cart = reverse("storefront_cart", args=[self.tenant.slug])
        cart_item = reverse(
            "storefront_cart_item", args=[self.tenant.slug, self.product.pk]
        )
        visitor.post(cart_item, {"action": "add"})
        visitor.post(cart_item, {"action": "update", "quantity": 2})
        token = visitor.get(cart).context["token"]
        receipt = visitor.post(
            cart,
            {
                "checkout": token,
                "name": self.order.name,
                "email": self.order.email,
                "phone": self.order.phone,
                "address": self.order.address,
            },
        )
        self.assertContains(receipt, "Order received")
        self.order = receipt.context["order"]
        path = receipt.context["tracking_path"]
        self.assertContains(visitor.get(path), "Pending")
        self.action = reverse("catalog:order_action", args=[self.order.pk])
        cod_url = reverse("catalog:order_cod_update", args=[self.order.pk])
        self.client.post(cod_url, {"expected_amount": "10"})
        self.assertFalse(StorefrontCOD.objects.exists())
        self.confirm()
        invoice = self.issue(
            self.draft(
                lines=[
                    self.line(item_id=self.product.pk, quantity="2", unit_price="5"),
                ]
            )
        )
        dispatch = {
            "action": "dispatch",
            "invoice_number": invoice.number,
            "goods_dispatched": "on",
        }
        self.client.post(self.action, dispatch)
        self.client.post(self.action, dispatch)
        self.assertEqual(StockMovement.objects.filter(kind="dispatch").count(), 1)
        self.assertEqual(StockBalance.objects.get(item=self.product).quantity, 10)
        tracking_url = reverse("catalog:order_tracking_update", args=[self.order.pk])
        self.client.post(
            tracking_url,
            {
                "courier": "Test courier",
                "tracking_number": "REF-123",
                "status": "shipped",
            },
        )
        self.client.post(cod_url, {"expected_amount": "10"})
        self.assertEqual(
            StorefrontCOD.objects.get().status_label, "Awaiting remittance"
        )
        payload = {
            "expected_amount": "10",
            "remitted_amount": "8",
            "courier_fee": "1",
            "remittance_reference": "SETTLEMENT-1",
        }
        self.client.post(cod_url, payload)
        self.assertEqual(StorefrontCOD.objects.get().variance, -1)
        self.assertEqual(StorefrontCOD.objects.get().status_label, "Discrepancy")
        self.client.post(cod_url, {**payload, "remitted_amount": "9"})
        self.assertEqual(StorefrontCOD.objects.get().status_label, "Reconciled")
        self.assertContains(
            self.client.get(reverse("catalog:order_queue")), "Reconciled"
        )
        self.client.post(
            tracking_url,
            {
                "courier": "Test courier",
                "tracking_number": "REF-123",
                "status": "delivered",
            },
        )
        tracking = visitor.get(path)
        self.assertContains(tracking, "Delivered")
        self.assertContains(tracking, "REF-123")
        self.assertNotContains(tracking, "SETTLEMENT-1")
