"""Value conservation, explicit unknown costs, and valuation access boundaries."""

import csv
import uuid
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.http import Http404
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.catalog.models import CatalogItem
from apps.inventory.models import (
    MAX_STOCK,
    StockAdjustment,
    StockBalance,
    StockMovement,
    Warehouse,
)
from apps.inventory.selectors import stock_discrepancies
from apps.inventory.services import adjust_stock
from apps.inventory.test_adjustments import AdjustmentFixtures
from apps.inventory.test_dispatches import DispatchFixtures
from apps.reports.operations import operations_report
from apps.tenants.models import Tenant, TenantMembership


class InventoryValuationTests(AdjustmentFixtures, TestCase):
    def position(self, wh=None):
        return StockBalance.objects.get(warehouse=wh or self.main, item=self.item)

    def assertValue(self, quantity, value, average, wh=None):
        row = self.position(wh)
        self.assertEqual(row.quantity, Decimal(quantity))
        self.assertEqual(
            row.inventory_value, Decimal(value) if value is not None else None
        )
        self.assertEqual(
            row.average_unit_cost, Decimal(average) if average is not None else None
        )
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_purchase_receipts_use_saved_purchase_prices_and_weighted_average(self):
        first = self.receipt()  # 6 x 0.335 = 2.01, never the catalog selling price.
        other = self.transition(
            self.save(
                lines=[{**self.lines[0], "quantity": "10", "unit_price": "1.005"}]
            )
        )
        self.receipt(
            order_id=other.pk,
            lines=[{"order_line_id": other.lines.get().pk, "quantity": "2"}],
        )
        self.assertValue("8", "4.02", "0.502500")
        self.assertEqual(first.lines.get().unit_cost, Decimal("0.335000"))
        self.reverse(first)
        # Receipt correction removes current carrying value, as an average-cost outflow.
        self.assertValue("2", "1.00", "0.500000")
        self.assertEqual(
            StockMovement.objects.get(kind="reversal").value_delta, Decimal("-3.02")
        )

    def test_transfer_conserves_paise_and_final_outflow_leaves_no_residual(self):
        self.adjust(quantity="3", unit_cost="0.333333")
        transfer = self.transfer(quantity="1")
        self.assertValue("2", "0.67", "0.335000")
        self.assertValue("1", "0.33", "0.330000", self.shop)
        self.assertEqual(
            sum(
                StockMovement.objects.filter(transfer=transfer).values_list(
                    "value_delta", flat=True
                )
            ),
            0,
        )
        self.transfer(quantity="2")
        self.assertValue("0", "0.00", None)
        self.assertValue("3", "1.00", "0.333333", self.shop)

    def test_unknown_opening_and_mixed_receipts_stay_explicitly_unvalued(self):
        self.adjust(quantity="3")
        self.assertValue("3", None, None)
        self.receipt()
        self.assertValue("9", None, None)
        # An explicit, reviewed count establishes value for the whole position.
        self.count("9", unit_cost="2.50")
        self.assertValue("9", "22.50", "2.500000")
        self.transfer(quantity="2")
        self.assertValue("7", "17.50", "2.500000")
        self.assertValue("2", "5.00", "2.500000", self.shop)

    def test_unknown_transfer_invalidates_destination_without_presenting_partial_value(
        self,
    ):
        self.adjust(quantity="2", unit_cost="10", warehouse_id=self.shop.pk)
        self.adjust(quantity="3")
        transfer = self.transfer(quantity="1")
        self.assertValue("3", None, None, self.shop)
        self.assertTrue(
            all(
                leg.value_delta is None and leg.unit_cost is None
                for leg in StockMovement.objects.filter(transfer=transfer)
            )
        )
        self.count("2", unit_cost="5")
        self.transfer(quantity="2")
        self.assertValue("5", None, None, self.shop)

    def test_same_quantity_count_preserves_exact_value_despite_average_rounding(self):
        self.adjust(quantity="1000000", unit_cost="0.333333")
        # Two rounded outflows leave a paise not represented by the six-place
        # average. A subsequent no-change count must not discard it.
        self.transfer(quantity="1")
        self.transfer(quantity="1")
        before = self.position()
        self.assertEqual(before.inventory_value, Decimal("333332.34"))
        record = self.count(str(before.quantity))
        self.assertEqual(record.value_after, before.inventory_value)
        self.assertEqual(self.position().inventory_value, before.inventory_value)
        self.assertFalse(StockMovement.objects.filter(adjustment=record).exists())

    def test_zero_quantity_recost_is_retained_without_fake_quantity_movement(self):
        self.adjust(quantity="3", unit_cost="2")
        record = self.count("3", unit_cost="4")
        self.assertEqual(record.value_after, 12)
        self.assertEqual(record.unit_cost, 4)
        self.assertFalse(StockMovement.objects.filter(adjustment=record).exists())
        self.assertValue("3", "12", "4")
        self.count("0")
        self.assertValue("0", "0.00", None)

    def test_stocktake_changes_value_by_average_cost_and_allows_explicit_zero_cost(
        self,
    ):
        self.adjust(quantity="3", unit_cost="0.333333")
        self.count("2")
        self.assertValue("2", "0.67", "0.335000")
        self.count("4")
        self.assertValue("4", "1.34", "0.335000")
        self.count("4", unit_cost="0")
        self.assertValue("4", "0.00", "0.000000")

    def test_maximum_supported_quantity_and_cost_and_tiny_costed_quantity(self):
        self.adjust(quantity=MAX_STOCK, unit_cost="999999999999.999999")
        self.assertValue(
            MAX_STOCK, "99999999999999999800000000.00", "999999999999.999999"
        )
        self.count("0.0001", unit_cost="999999999999.999999")
        # Rounding to paise can make the calculated average exceed the input limit.
        self.assertValue("0.0001", "100000000.00", "1000000000000.000000")
        self.transfer(quantity="0.0001")
        self.assertValue("0", "0.00", None)
        self.assertValue("0.0001", "100000000.00", "1000000000000", self.shop)

    def test_invalid_costs_fail_without_any_posting(self):
        for cost in ("-1", "NaN", "Infinity", "0.0000001", "1000000000000", True, 0.1):
            with self.subTest(cost=cost), self.assertRaises(ValidationError):
                self.adjust(unit_cost=cost)
        self.assertFalse(StockBalance.objects.exists())
        self.assertFalse(StockAdjustment.objects.exists())

    def test_replay_and_audit_failure_do_not_revalue_twice(self):
        key = uuid.uuid4()
        record = self.adjust(quantity="3", unit_cost="2", key=key)
        self.assertEqual(self.adjust(quantity="3", unit_cost="2", key=key), record)
        with self.assertRaises(ValidationError):
            self.adjust(quantity="3", unit_cost="3", key=key)
        with patch("apps.inventory.services.record_event", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.count("3", unit_cost="4")
        self.assertValue("3", "6", "2")
        self.assertEqual(StockAdjustment.objects.count(), 1)

    def test_current_role_and_tenant_are_rechecked_for_recosting(self):
        self.adjust(quantity="3", unit_cost="2")
        for role in ("viewer", "staff"):
            self.membership.role = role
            self.membership.save()
            with self.assertRaises(PermissionDenied):
                self.count("3", unit_cost="4")
        self.membership.role = "owner"
        self.membership.save()
        other = Tenant.objects.create(
            name="Foreign valuation", slug="foreign-valuation"
        )
        with self.assertRaises(PermissionDenied):
            self.count("3", unit_cost="4", tenant=other)
        TenantMembership.objects.create(tenant=other, user=self.owner, role="owner")
        with self.assertRaises(Http404):
            self.count("3", unit_cost="4", tenant=other)
        self.assertValue("3", "6", "2")

    def test_database_rejects_partial_balance_valuation_and_history_cost_changes(self):
        record = self.adjust(quantity="3", unit_cost="2")
        row = self.position()
        for values in (
            {"inventory_value": -1},
            {"average_unit_cost": None},
            {"inventory_value": None},
        ):
            with self.subTest(values=values), self.assertRaises(IntegrityError):
                with transaction.atomic():
                    StockBalance.objects.filter(pk=row.pk).update(**values)
        for table, pk in (
            ("inventory_stockadjustment", record.pk),
            ("inventory_stockmovement", StockMovement.objects.get().pk),
        ):
            with self.assertRaises(DatabaseError), transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(f"UPDATE {table} SET unit_cost=99 WHERE id=%s", [pk])

    def test_reconciliation_detects_value_corruption_without_quantity_changes(self):
        self.adjust(quantity="3", unit_cost="2")
        StockBalance.objects.filter(pk=self.position().pk).update(inventory_value=7)
        self.assertTrue(
            any("valuation" in error for error in stock_discrepancies(self.tenant))
        )

    def test_report_and_csv_preserve_costs_filters_unknowns_and_permissions(self):
        self.adjust(quantity="3", unit_cost="2")
        self.adjust(quantity="4", warehouse_id=self.shop.pk)
        report = operations_report(self.tenant, {})
        self.assertEqual(report["valuation_summary"]["valued_inventory"], 6)
        self.assertEqual(report["valuation_summary"]["unvalued_positions"], 1)
        url = reverse("reports:export_operations", args=["stock-valuation"])
        response = self.client.get(url)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        rows = list(csv.DictReader(StringIO(response.content.decode())))
        self.assertEqual(rows[0]["inventory_value_inr"], "6.00")
        self.assertEqual(rows[1]["valuation_status"], "unvalued")
        self.assertEqual(rows[1]["inventory_value_inr"], "")
        filtered = self.client.get(
            url, {"warehouse": self.shop.pk, "end": "2020-01-01"}
        )
        rows = list(csv.DictReader(StringIO(filtered.content.decode())))
        self.assertEqual(
            len(rows), 1
        )  # Current valuation ignores historical date filters.
        self.assertEqual(rows[0]["warehouse_code"], "SHOP")
        page = self.client.get(reverse("reports:operations"))
        self.assertContains(page, "Current inventory valuation")
        self.assertContains(page, "Unvalued")
        self.membership.role = "viewer"
        self.membership.save()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertContains(self.client.get(reverse("reports:operations")), "Unvalued")
        self.assertNotContains(
            self.client.get(reverse("reports:operations")),
            "Export inventory valuation CSV",
        )

    def test_cost_review_and_permanent_record_display_explicit_zero_cost(self):
        url = reverse("inventory:opening")
        data = self.payload(quantity="3", unit_cost="0")
        preview = self.client.post(url, data)
        self.assertContains(preview, "sets the value of all counted stock")
        self.assertFalse(StockAdjustment.objects.exists())
        response = self.client.post(
            url,
            {**data, "stage": "post", "expected_revision": 0, "expected_quantity": "0"},
        )
        record = StockAdjustment.objects.get()
        self.assertEqual(response.status_code, 302)
        detail = self.client.get(
            reverse("inventory:adjustment_detail", args=[record.pk])
        )
        self.assertContains(detail, "Inventory value after count (INR)")
        self.assertContains(detail, "0.00")
        self.assertEqual(AuditEvent.objects.filter(action="stock.opening").count(), 1)

    def test_valuation_export_isolates_foreign_values_and_enforces_csv_safety(self):
        self.adjust(quantity="3", unit_cost="2")
        other = Tenant.objects.create(name="Secret costs", slug="secret-costs")
        wh = Warehouse.objects.create(
            tenant=other, created_by=self.owner, code="SECRET", name="Secret costs"
        )
        item = CatalogItem.objects.create(
            tenant=other, created_by=self.owner, name="Secret product", unit="pcs"
        )
        StockBalance.objects.create(
            tenant=other,
            warehouse=wh,
            item=item,
            unit="pcs",
            quantity=1,
            average_unit_cost="987654.321",
            inventory_value="987654.32",
        )
        url = reverse("reports:export_operations", args=["stock-valuation"])
        response = self.client.get(url)
        self.assertNotContains(response, "SECRET")
        self.assertNotContains(response, "987654")
        self.assertEqual(self.client.get(url, {"warehouse": wh.pk}).status_code, 400)
        with patch("apps.reports.operation_views.MAX_EXPORT_ROWS", 0):
            self.assertEqual(self.client.get(url).status_code, 413)
        self.item.name = "=FORMULA()"
        self.item.save(update_fields=["name"])
        rows = list(csv.DictReader(StringIO(self.client.get(url).content.decode())))
        self.assertEqual(rows[0]["product"], "'=FORMULA()")
        self.assertEqual(rows[0]["inventory_value_inr"], "6.00")


class DispatchValuationTests(DispatchFixtures, TestCase):
    def recost(self, cost):
        row = StockBalance.objects.get(warehouse=self.wh, item=self.product)
        return adjust_stock(
            tenant=self.tenant,
            actor=self.owner,
            warehouse_id=self.wh.pk,
            item_id=self.product.pk,
            kind="stocktake",
            quantity=row.quantity,
            unit_cost=cost,
            reason="Reviewed cost",
            expected_revision=row.revision,
            expected_quantity=row.quantity,
            expected_unit="pcs",
            key=uuid.uuid4(),
        )

    def test_return_restores_exact_original_value_after_average_changes(self):
        self.recost("0.333333")  # 12 units, carrying value 4.00.
        sent = self.dispatch()  # 4 units remove 1.33, leaving 2.67.
        self.recost("2")  # Remaining 8 units are now worth 16.00.
        self.reverse(sent)
        row = StockBalance.objects.get(warehouse=self.wh, item=self.product)
        self.assertEqual(row.quantity, 12)
        self.assertEqual(row.inventory_value, Decimal("17.33"))
        self.assertEqual(row.average_unit_cost, Decimal("1.444167"))
        legs = StockMovement.objects.filter(dispatch_line__dispatch=sent)
        self.assertEqual(sum(leg.value_delta for leg in legs), 0)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_unknown_historical_return_invalidates_later_valued_stock(self):
        sent = self.dispatch()
        self.recost("2")
        self.reverse(sent)
        row = StockBalance.objects.get(warehouse=self.wh, item=self.product)
        self.assertIsNone(row.inventory_value)
        self.assertIsNone(row.average_unit_cost)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_failed_dispatch_and_failed_return_leave_value_unchanged(self):
        self.recost("2")
        with patch("apps.inventory.services.record_event", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.dispatch()
        row = StockBalance.objects.get(warehouse=self.wh, item=self.product)
        self.assertEqual(row.inventory_value, 24)
        sent = self.dispatch()
        with patch("apps.inventory.services.record_event", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.reverse(sent)
        row.refresh_from_db()
        self.assertEqual(row.quantity, 8)
        self.assertEqual(row.inventory_value, 16)


class ValuationConcurrencyTests(AdjustmentFixtures, TransactionTestCase):
    def test_competing_cost_reviews_cannot_silently_overwrite_value(self):
        from apps.inventory.tests import InventoryConcurrencyTests

        self.adjust(quantity="3", unit_cost="2")
        parallel = InventoryConcurrencyTests.parallel.__get__(self)
        results = parallel(
            lambda: self.adjust(
                kind="stocktake",
                quantity="3",
                unit_cost="4",
                expected_revision=1,
                expected_quantity="3",
            )
        )
        self.assertCountEqual(results, ["posted", "rejected"])
        row = StockBalance.objects.get(warehouse=self.main, item=self.item)
        self.assertEqual(row.inventory_value, 12)
        self.assertEqual(StockAdjustment.objects.count(), 2)
        self.assertEqual(stock_discrepancies(self.tenant), [])
