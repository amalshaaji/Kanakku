import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, close_old_connections, connection, transaction
from django.http import Http404
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from apps.catalog.models import CatalogItem
from apps.catalog.services import EDITABLE_FIELDS, update_catalog_item
from apps.inventory.models import (
    MAX_STOCK,
    GoodsReceipt,
    GoodsReceiptLine,
    StockBalance,
    StockMovement,
    StockTransfer,
    Warehouse,
)
from apps.inventory.selectors import receipt_lines, stock_discrepancies
from apps.inventory.services import (
    receive_goods,
    reverse_receipt,
    save_warehouse,
    set_reorder_point,
    transfer_stock,
)
from apps.purchasing.test_orders import OrderFixtures
from apps.tenants.models import Tenant


class InventoryFixtures(OrderFixtures):
    def setUp(self):
        super().setUp()
        self.order = self.transition(
            self.save(lines=[{**self.lines[0], "quantity": "10"}])
        )
        self.line = self.order.lines.get()
        self.main = save_warehouse(
            tenant=self.tenant,
            actor=self.owner,
            values={"code": "main", "name": "Main"},
            key=uuid.uuid4(),
        )
        self.shop = save_warehouse(
            tenant=self.tenant,
            actor=self.owner,
            values={"code": "shop", "name": "Shop"},
            key=uuid.uuid4(),
        )

    def receipt(self, **kwargs):
        with patch("apps.inventory.services.today_for", return_value=date(2026, 12, 3)):
            return receive_goods(
                **{
                    "tenant": self.tenant,
                    "actor": self.owner,
                    "order_id": self.order.pk,
                    "warehouse_id": self.main.pk,
                    "received_on": date(2026, 12, 3),
                    "reference": "DN-" + uuid.uuid4().hex[:8],
                    "lines": [{"order_line_id": self.line.pk, "quantity": "6"}],
                    "key": uuid.uuid4(),
                    **kwargs,
                }
            )

    def transfer(self, **kwargs):
        return transfer_stock(
            **{
                "tenant": self.tenant,
                "actor": self.owner,
                "source_id": self.main.pk,
                "destination_id": self.shop.pk,
                "item_id": self.item.pk,
                "quantity": "3",
                "key": uuid.uuid4(),
                **kwargs,
            }
        )

    def reverse(self, receipt, **kwargs):
        return reverse_receipt(
            **{
                "tenant": self.tenant,
                "actor": self.owner,
                "receipt_id": receipt.pk,
                "reason": "Delivery note corrected",
                "key": uuid.uuid4(),
                **kwargs,
            }
        )

    def stock(self, wh):
        return StockBalance.objects.get(warehouse=wh, item=self.item).quantity


class InventoryTests(InventoryFixtures, TestCase):
    def test_receipt_batch_expiry_register_excludes_reversed_deliveries(self):
        lines = [
            {"order_line_id": self.line.pk, "quantity": "2", "expires_on": "2026-12-15"}
        ]
        with self.assertRaises(ValidationError):
            self.receipt(lines=lines)
        receipt = self.receipt(lines=[{**lines[0], "batch_code": " LOT-27 "}])
        line = receipt.lines.get()
        self.assertEqual(line.batch_code, "LOT-27")
        self.assertEqual(line.expires_on, date(2026, 12, 15))
        detail = self.client.get(reverse("inventory:receipt_detail", args=[receipt.pk]))
        self.assertContains(detail, "LOT-27")
        url = reverse("inventory:batch_register")
        with patch("apps.inventory.views.today_for", return_value=date(2026, 12, 3)):
            self.assertContains(self.client.get(url, {"expiry": "soon"}), "LOT-27")
            self.assertNotContains(
                self.client.get(url, {"expiry": "expired"}), "LOT-27"
            )
        self.reverse(receipt)
        self.assertNotContains(self.client.get(url), "LOT-27")

    def test_partial_receipts_update_remaining_and_stock_without_changing_order_terms(
        self,
    ):
        self.receipt(lines=[{"order_line_id": self.line.pk, "quantity": "4"}])
        self.assertEqual(self.stock(self.main), 4)
        self.assertEqual(receipt_lines(self.order)[0].remaining_quantity, 6)
        self.receipt()
        self.assertEqual(self.stock(self.main), 10)
        self.assertEqual(receipt_lines(self.order)[0].remaining_quantity, 0)
        self.order.refresh_from_db()
        self.assertEqual(self.order.revision, 2)
        self.assertEqual(StockMovement.objects.count(), 2)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_over_receiving_and_duplicate_order_lines_are_rejected_atomically(self):
        for lines in [
            [{"order_line_id": self.line.pk, "quantity": "11"}],
            [{"order_line_id": self.line.pk, "quantity": "2"}] * 2,
        ]:
            with self.assertRaises(ValidationError):
                self.receipt(lines=lines)
        self.assertFalse(GoodsReceipt.objects.exists())
        self.assertFalse(StockBalance.objects.exists())
        self.receipt()
        with self.assertRaises(ValidationError):
            self.receipt(lines=[{"order_line_id": self.line.pk, "quantity": "5"}])
        self.assertEqual(self.stock(self.main), 6)

    def test_retries_reuse_receipt_and_reference_cannot_be_used_twice(self):
        key = uuid.uuid4()
        receipt = self.receipt(key=key, reference="DN-1")
        self.assertEqual(self.receipt(key=key, reference="DN-1").pk, receipt.pk)
        self.assertEqual(self.stock(self.main), 6)
        with self.assertRaises(ValidationError):
            self.receipt(reference=" dn-1 ")
        with self.assertRaises(ValidationError):
            self.receipt(
                key=key,
                reference="DN-1",
                lines=[{"order_line_id": self.line.pk, "quantity": "1"}],
            )
        self.assertEqual(GoodsReceipt.objects.count(), 1)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_nonfinite_float_zero_precision_and_missing_quantities_are_rejected(self):
        for qty in [
            "NaN",
            "Infinity",
            "-1",
            "0",
            "1.00001",
            "1000000",
            True,
            0.1,
            None,
        ]:
            with self.subTest(qty=qty), self.assertRaises(ValidationError):
                self.receipt(lines=[{"order_line_id": self.line.pk, "quantity": qty}])
        for lines in [[], [{}], "invalid"]:
            with self.assertRaises(ValidationError):
                self.receipt(lines=lines)
        self.assertFalse(GoodsReceipt.objects.exists())

    def test_dates_and_delivery_reference_validation(self):
        for kwargs in [
            {"received_on": "bad"},
            {"received_on": "2026-12-02"},
            {"received_on": "2026-12-04"},
            {"reference": ""},
            {"reference": "x" * 101},
            {"reference": "ß" * 100},
        ]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValidationError):
                self.receipt(**kwargs)
        self.assertFalse(GoodsReceipt.objects.exists())

    def test_foreign_warehouses_and_other_order_lines_cannot_receive_stock(self):
        other = Tenant.objects.create(name="Other inventory", slug="other-inventory")
        wh = Warehouse.objects.create(
            tenant=other, created_by=self.owner, code="FOREIGN", name="Hidden warehouse"
        )
        with self.assertRaises(Http404):
            self.receipt(warehouse_id=wh.pk)
        another_order = self.transition(self.save())
        with self.assertRaises(Http404):
            self.receipt(
                lines=[{"order_line_id": another_order.lines.get().pk, "quantity": "1"}]
            )
        self.assertNotContains(
            self.client.get(reverse("inventory:warehouses")), "Hidden warehouse"
        )
        self.assertEqual(
            self.client.get(
                reverse("inventory:warehouse_update", args=[wh.pk])
            ).status_code,
            404,
        )

    def test_services_and_unissued_or_cancelled_orders_are_not_receivable(self):
        service = CatalogItem.objects.create(
            tenant=self.tenant,
            created_by=self.owner,
            name="Consulting",
            kind="service",
            unit="hour",
        )
        order = self.transition(
            self.save(
                lines=[{"item_id": service.pk, "quantity": "1", "unit_price": "20"}]
            )
        )
        self.assertEqual(receipt_lines(order), [])
        with self.assertRaises(ValidationError):
            self.receipt(
                order_id=order.pk,
                lines=[{"order_line_id": order.lines.get().pk, "quantity": "1"}],
            )
        draft = self.save()
        with self.assertRaises(ValidationError):
            self.receipt(order_id=draft.pk)
        self.transition(self.order, action="cancel", reason="Cancelled by buyer")
        with self.assertRaises(ValidationError):
            self.receipt()

    def test_two_order_lines_for_one_product_accumulate_correctly(self):
        order = self.transition(
            self.save(
                lines=[
                    {**self.lines[0], "quantity": "4"},
                    {**self.lines[0], "quantity": "6"},
                ]
            )
        )
        lines = list(order.lines.all())
        self.receipt(
            order_id=order.pk,
            lines=[
                {"order_line_id": line.pk, "quantity": str(line.quantity)}
                for line in lines
            ],
        )
        self.assertEqual(self.stock(self.main), 10)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_transfer_has_two_paired_legs_and_idempotent_balance_changes(self):
        self.receipt()
        key = uuid.uuid4()
        transfer = self.transfer(key=key)
        self.assertEqual(self.transfer(key=key).pk, transfer.pk)
        self.assertEqual(self.stock(self.main), 3)
        self.assertEqual(self.stock(self.shop), 3)
        legs = list(
            StockMovement.objects.filter(transfer=transfer).values_list(
                "quantity", flat=True
            )
        )
        self.assertEqual(set(legs), {Decimal("-3"), Decimal("3")})
        self.assertEqual(stock_discrepancies(self.tenant), [])
        with self.assertRaises(ValidationError):
            self.transfer(quantity="4")
        with self.assertRaises(ValidationError):
            self.transfer(destination_id=self.main.pk)
        self.assertEqual(StockTransfer.objects.count(), 1)
        self.assertEqual(self.stock(self.main), 3)

    def test_destination_overflow_rolls_back_source_debit(self):
        self.receipt()
        set_reorder_point(
            tenant=self.tenant,
            actor=self.owner,
            warehouse_id=self.shop.pk,
            item_id=self.item.pk,
            reorder_point="0",
            key=uuid.uuid4(),
        )
        StockBalance.objects.filter(warehouse=self.shop).update(
            quantity=Decimal(MAX_STOCK)
        )
        with self.assertRaises(ValidationError):
            self.transfer(quantity="1")
        self.assertEqual(self.stock(self.main), 6)
        self.assertEqual(self.stock(self.shop), Decimal(MAX_STOCK))
        self.assertFalse(StockTransfer.objects.exists())

    def test_reversal_requires_stock_and_preserves_history_and_reference(self):
        receipt = self.receipt(reference="DN-1")
        self.transfer(quantity="5")
        with self.assertRaises(ValidationError):
            self.reverse(receipt)
        receipt.refresh_from_db()
        self.assertIsNone(receipt.reversed_at)
        self.transfer(source_id=self.shop.pk, destination_id=self.main.pk, quantity="5")
        key = uuid.uuid4()
        self.reverse(receipt, key=key)
        self.assertEqual(self.reverse(receipt, key=key).pk, receipt.pk)
        self.assertEqual(self.stock(self.main), 0)
        self.assertEqual(receipt_lines(self.order)[0].remaining_quantity, 10)
        self.assertEqual(GoodsReceiptLine.objects.count(), 1)
        self.assertEqual(StockMovement.objects.filter(kind="reversal").count(), 1)
        with self.assertRaises(ValidationError):
            self.reverse(receipt)
        with self.assertRaises(ValidationError):
            self.receipt(reference="DN-1")
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_cancelled_order_retains_received_stock_and_can_reverse_mistakes(self):
        receipt = self.receipt()
        self.transition(self.order, action="cancel", reason="Cancel remaining goods")
        self.assertEqual(self.stock(self.main), 6)
        with self.assertRaises(ValidationError):
            self.receipt(reference="DN-2")
        self.reverse(receipt)
        self.assertEqual(self.stock(self.main), 0)

    def test_warehouse_archiving_and_code_changes_do_not_strand_stock(self):
        self.receipt()
        values = {"code": "MAIN", "name": "Renamed", "active": False}
        with self.assertRaises(ValidationError):
            save_warehouse(
                tenant=self.tenant,
                actor=self.owner,
                values=values,
                key=uuid.uuid4(),
                warehouse_id=self.main.pk,
                revision=1,
            )
        with self.assertRaises(ValidationError):
            save_warehouse(
                tenant=self.tenant,
                actor=self.owner,
                values={**values, "code": "NEW", "active": True},
                key=uuid.uuid4(),
                warehouse_id=self.main.pk,
                revision=1,
            )
        self.transfer(quantity="6")
        obj = save_warehouse(
            tenant=self.tenant,
            actor=self.owner,
            values=values,
            key=uuid.uuid4(),
            warehouse_id=self.main.pk,
            revision=1,
        )
        self.assertFalse(obj.active)
        with self.assertRaises(Http404):
            self.receipt()
        with self.assertRaises(ValidationError):
            save_warehouse(
                tenant=self.tenant,
                actor=self.owner,
                values=values,
                key=uuid.uuid4(),
                warehouse_id=self.main.pk,
                revision=1,
            )

    def test_reorder_alerts_include_equality_and_zero_disables_alerts(self):
        self.receipt()
        kwargs = {
            "tenant": self.tenant,
            "actor": self.owner,
            "warehouse_id": self.main.pk,
            "item_id": self.item.pk,
        }
        set_reorder_point(**kwargs, reorder_point="6", key=uuid.uuid4())
        response = self.client.get(reverse("inventory:stock"), {"low": "1"})
        self.assertContains(response, self.item.name)
        self.assertEqual(response.context["low_count"], 1)
        set_reorder_point(**kwargs, reorder_point="0", key=uuid.uuid4())
        self.assertEqual(
            self.client.get(reverse("inventory:stock")).context["low_count"], 0
        )
        set_reorder_point(
            **{**kwargs, "warehouse_id": self.shop.pk},
            reorder_point="1",
            key=uuid.uuid4(),
        )
        self.assertEqual(self.stock(self.shop), 0)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(
            self.client.get(reverse("inventory:stock")).context["low_count"], 1
        )

    def test_product_unit_and_type_are_fixed_after_order_or_stock_setup(self):
        values = {field: getattr(self.item, field) for field in EDITABLE_FIELDS}
        for changes in [{"unit": "box"}, {"kind": "service"}]:
            with self.assertRaises(ValidationError):
                update_catalog_item(
                    tenant=self.tenant,
                    actor=self.owner,
                    item_id=self.item.pk,
                    values={**values, **changes},
                )
        self.receipt()
        update_catalog_item(
            tenant=self.tenant,
            actor=self.owner,
            item_id=self.item.pk,
            values={**values, "name": "Renamed product"},
        )
        self.assertEqual(StockMovement.objects.get().item_name, "Original item")
        self.assertContains(
            self.client.get(reverse("inventory:movements"), {"q": "Original item"}),
            "Original item",
        )
        self.item.active = False
        self.item.save()
        self.transfer()
        with self.assertRaises(ValidationError):
            self.receipt(reference="DN-2")

    def test_audit_failure_rolls_back_receipt_transfer_and_reversal(self):
        with patch(
            "apps.inventory.services.record_event", side_effect=RuntimeError("audit")
        ):
            with self.assertRaises(RuntimeError):
                self.receipt()
        self.assertFalse(GoodsReceipt.objects.exists())
        self.assertFalse(StockBalance.objects.exists())
        receipt = self.receipt()
        with patch(
            "apps.inventory.services.record_event", side_effect=RuntimeError("audit")
        ):
            with self.assertRaises(RuntimeError):
                self.transfer()
            with self.assertRaises(RuntimeError):
                self.reverse(receipt)
        receipt.refresh_from_db()
        self.assertIsNone(receipt.reversed_at)
        self.assertEqual(self.stock(self.main), 6)
        self.assertFalse(StockTransfer.objects.exists())
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_ledger_and_receipt_lines_are_immutable_in_python_and_database(self):
        receipt = self.receipt()
        movement = StockMovement.objects.get()
        line = receipt.lines.get()
        for row in [movement, line]:
            with self.assertRaises(ValidationError):
                row.save()
            with self.assertRaises(ValidationError):
                row.delete()
            with self.assertRaises(ValidationError):
                type(row).objects.filter(pk=row.pk).update(quantity=1)
            with self.assertRaises(ValidationError):
                type(row).objects.filter(pk=row.pk).delete()
        for table, pk in [
            ("inventory_stockmovement", movement.pk),
            ("inventory_goodsreceiptline", line.pk),
        ]:
            with self.assertRaises(DatabaseError), transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(f"UPDATE {table} SET quantity=1 WHERE id=%s", [pk])
        self.assertEqual(stock_discrepancies(self.tenant), [])
        StockBalance.objects.filter(tenant=self.tenant).update(quantity=1)
        self.assertTrue(stock_discrepancies(self.tenant))
        with self.assertRaises(CommandError):
            call_command("check_stock", tenant=str(self.tenant.pk))

    def test_permissions_revocation_csrf_and_post_only_reversals(self):
        receipt = self.receipt()
        for role in ["staff", "viewer"]:
            self.membership.role = role
            self.membership.save()
            for name in ["stock", "warehouses", "movements"]:
                self.assertEqual(
                    self.client.get(reverse("inventory:" + name)).status_code, 200
                )
            for name in ["warehouse_create", "transfer", "reorder"]:
                self.assertEqual(
                    self.client.get(reverse("inventory:" + name)).status_code, 403
                )
            self.assertEqual(
                self.client.post(
                    reverse("inventory:receipt_reverse", args=[receipt.pk]), {}
                ).status_code,
                403,
            )
            with self.assertRaises(PermissionDenied):
                self.transfer()
        self.membership.role = "manager"
        self.membership.save()
        self.assertEqual(
            self.client.get(
                reverse("inventory:receipt_reverse", args=[receipt.pk])
            ).status_code,
            405,
        )
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.owner)
        self.assertEqual(
            csrf.post(
                reverse("inventory:receipt_reverse", args=[receipt.pk]), {}
            ).status_code,
            403,
        )
        self.membership.status = "inactive"
        self.membership.save()
        with self.assertRaises(PermissionDenied):
            self.reverse(receipt)

    def test_receipt_form_and_order_progress_and_missing_reversal_reason(self):
        response = self.client.post(
            reverse("inventory:receive", args=[self.order.pk]),
            {
                "key": uuid.uuid4(),
                "warehouse": self.main.pk,
                "received_on": "2026-12-03",
                "reference": "DELIVERY 1",
                "lines-TOTAL_FORMS": "1",
                "lines-INITIAL_FORMS": "1",
                "lines-MAX_NUM_FORMS": "100",
                "lines-MIN_NUM_FORMS": "0",
                "lines-0-order_line_id": self.line.pk,
                "lines-0-quantity": "4",
            },
        )
        receipt = GoodsReceipt.objects.get()
        self.assertRedirects(
            response, reverse("inventory:receipt_detail", args=[receipt.pk])
        )
        detail = self.client.get(
            reverse("purchase_orders:detail", args=[self.order.pk])
        )
        self.assertEqual(detail.context["lines"][0].received_quantity, 4)
        self.assertEqual(detail.context["lines"][0].remaining_quantity, 6)
        response = self.client.post(
            reverse("inventory:receipt_reverse", args=[receipt.pk]),
            {"key": uuid.uuid4()},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.stock(self.main), 4)

    def test_reconciliation_detects_unit_and_transfer_header_corruption(self):
        self.receipt()
        transfer = self.transfer()
        self.assertEqual(stock_discrepancies(self.tenant), [])
        StockTransfer.objects.filter(pk=transfer.pk).update(quantity=1)
        self.assertTrue(
            any("Transfer" in error for error in stock_discrepancies(self.tenant))
        )
        StockTransfer.objects.filter(pk=transfer.pk).update(quantity=transfer.quantity)
        StockBalance.objects.filter(warehouse=self.main, item=self.item).update(
            unit="wrong"
        )
        self.assertTrue(stock_discrepancies(self.tenant))


class InventoryConcurrencyTests(InventoryFixtures, TransactionTestCase):
    def parallel(self, operation):
        barrier = Barrier(2)

        def run(_):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                try:
                    operation()
                    return "posted"
                except ValidationError:
                    return "rejected"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run, range(2)))

    def test_simultaneous_receipts_cannot_exceed_order_quantity(self):
        self.assertCountEqual(
            self.parallel(lambda: self.receipt()), ["posted", "rejected"]
        )
        self.assertEqual(self.stock(self.main), 6)
        self.assertEqual(GoodsReceipt.objects.count(), 1)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_simultaneous_transfers_cannot_overdraw_stock(self):
        self.receipt()
        self.assertCountEqual(
            self.parallel(lambda: self.transfer(quantity="4")), ["posted", "rejected"]
        )
        self.assertEqual(self.stock(self.main), 2)
        self.assertEqual(self.stock(self.shop), 4)
        self.assertEqual(stock_discrepancies(self.tenant), [])
