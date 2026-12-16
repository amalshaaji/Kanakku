from django.test import TestCase
from django.urls import reverse

from apps.catalog.models import StorefrontOrder, StorefrontOrderLine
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
