import csv
import io
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from apps.catalog.models import CatalogItem
from apps.inventory.models import GoodsReceipt, StockBalance, StockMovement, Warehouse
from apps.inventory.services import set_reorder_point
from apps.inventory.tests import InventoryFixtures
from apps.reports.operations import operations_report
from apps.tenants.models import Tenant


class PurchaseInventoryReportTests(InventoryFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.receipt_a = self.receipt(reference="DN-REPORT")
        self.transfer_a = self.transfer(quantity="2")
        set_reorder_point(
            tenant=self.tenant,
            actor=self.owner,
            warehouse_id=self.main.pk,
            item_id=self.item.pk,
            reorder_point="4",
            key=uuid.uuid4(),
        )
        self.box = CatalogItem.objects.create(
            tenant=self.tenant,
            created_by=self.owner,
            name="Boxes",
            kind="product",
            unit="box",
        )
        self.box_order = self.transition(
            self.save(
                lines=[{"item_id": self.box.pk, "quantity": "2", "unit_price": "5"}]
            )
        )
        self.receipt_b = self.receipt(
            order_id=self.box_order.pk,
            reference="BOX-REPORT",
            lines=[{"order_line_id": self.box_order.lines.get().pk, "quantity": "2"}],
        )

    def export(self, kind, filters=None):
        return self.client.get(
            reverse("reports:export_operations", args=[kind]), filters or {}
        )

    def test_totals_do_not_multiply_from_receipts_and_units_remain_separate(self):
        draft = self.save()
        cancelled = self.transition(self.save())
        self.transition(cancelled, action="cancel", reason="Order no longer needed")
        report = operations_report(self.tenant, {})
        self.assertEqual(
            report["summary"],
            {
                "draft_count": 1,
                "issued_count": 2,
                "cancelled_count": 1,
                "issued_value": Decimal("13.35"),
            },
        )
        self.assertEqual(
            {r["unit"]: r["quantity"] for r in report["stock_units"]},
            {"box": Decimal("2"), "pcs": Decimal("6")},
        )
        self.assertEqual(
            {r["unit"]: r["quantity"] for r in report["outstanding_units"]},
            {"pcs": Decimal("4")},
        )
        self.assertEqual(report["low_count"], 1)
        suppliers = list(report["supplier_totals"])
        self.assertEqual(len(suppliers), 1)
        self.assertEqual(suppliers[0]["order_count"], 2)
        self.assertEqual(suppliers[0]["order_value"], Decimal("13.35"))
        self.assertEqual(report["outstanding"].get().order_id, self.order.pk)
        self.assertIn(draft.pk, report["orders"].values_list("pk", flat=True))

    def test_business_day_filters_and_current_stock_are_distinct(
        self,
    ):
        self.tenant.timezone = "Asia/Kolkata"
        self.tenant.save()
        GoodsReceipt.objects.filter(
            pk__in=[self.receipt_a.pk, self.receipt_b.pk]
        ).update(created_at=datetime(2026, 12, 2, 19, tzinfo=UTC))
        type(self.transfer_a).objects.filter(pk=self.transfer_a.pk).update(
            created_at=datetime(2026, 12, 2, 20, tzinfo=UTC)
        )
        transfer = self.transfer(
            source_id=self.shop.pk, destination_id=self.main.pk, quantity="2"
        )
        type(transfer).objects.filter(pk=transfer.pk).update(
            created_at=datetime(2026, 12, 3, 20, tzinfo=UTC)
        )
        self.reverse(self.receipt_a)
        GoodsReceipt.objects.filter(pk=self.receipt_a.pk).update(
            reversed_at=datetime(2026, 12, 3, 21, tzinfo=UTC)
        )
        report = operations_report(
            self.tenant, {"start": date(2026, 12, 3), "end": date(2026, 12, 3)}
        )
        moves = list(report["movements"])
        self.assertEqual(len(moves), 4)
        self.assertTrue(all(m.business_date == date(2026, 12, 3) for m in moves))
        self.assertFalse(any(m.kind == "reversal" for m in moves))
        self.assertEqual(
            {r["unit"]: r["quantity"] for r in report["stock_units"]},
            {"box": Decimal("2"), "pcs": Decimal("0")},
        )
        self.assertEqual(report["outstanding"].get().remaining_quantity, 10)
        next_day = operations_report(
            self.tenant, {"start": date(2026, 12, 4), "end": date(2026, 12, 4)}
        )
        self.assertEqual(next_day["movements"].count(), 3)
        self.assertEqual(next_day["summary"]["issued_count"], 0)
        self.assertEqual(next_day["stocks"].count(), 3)

    def test_warehouse_filter_only_applies_to_stock_and_movement_data(self):
        report = operations_report(self.tenant, {"warehouse": self.shop})
        self.assertEqual(report["stocks"].count(), 1)
        self.assertEqual(report["stocks"].get().quantity, 2)
        self.assertEqual(report["movements"].count(), 1)
        self.assertEqual(report["summary"]["issued_count"], 2)
        self.assertEqual(report["outstanding"].get().remaining_quantity, 4)

    def test_foreign_warehouse_and_invalid_dates_do_not_fall_back_to_unfiltered_reports(
        self,
    ):
        other = Tenant.objects.create(name="Other reports", slug="other-reports")
        wh = Warehouse.objects.create(
            tenant=other, created_by=self.owner, code="HIDDEN", name="Foreign warehouse"
        )
        for filters in [
            {"warehouse": wh.pk},
            {"warehouse": "invalid"},
            {"start": "bad"},
            {"start": "2026-12-04", "end": "2026-12-03"},
        ]:
            page = self.client.get(reverse("reports:operations"), filters)
            self.assertEqual(page.status_code, 400)
            self.assertNotContains(page, "Foreign warehouse", status_code=400)
            self.assertEqual(self.export("stock-balances", filters).status_code, 400)

    def test_read_and_export_permissions_get_only_and_private_responses(self):
        self.membership.role = "viewer"
        self.membership.save()
        response = self.client.get(reverse("reports:operations"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["can_export"])
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(self.export("stock-balances").status_code, 403)
        self.assertEqual(
            self.client.post(reverse("reports:operations"), {}).status_code, 405
        )
        self.membership.role = "manager"
        self.membership.save()
        self.assertEqual(self.export("stock-balances").status_code, 200)
        self.assertEqual(self.export("unknown").status_code, 404)
        self.membership.status = "inactive"
        self.membership.save()
        self.assertEqual(
            self.client.get(reverse("reports:operations")).status_code, 403
        )

    def test_csv_limits_formula_safety_and_numeric_signs(
        self,
    ):
        self.supplier.name = "=FORMULA()"
        self.supplier.save()
        self.save()
        response = self.export("purchase-orders")
        self.assertEqual(response.status_code, 200)
        rows = list(csv.DictReader(io.StringIO(response.content.decode())))
        self.assertTrue(any(row["supplier"] == "'=FORMULA()" for row in rows))
        self.assertTrue(all(row["as_of_utc"] for row in rows))
        self.assertEqual(response["Cache-Control"], "private, no-store")
        movement_response = self.export("stock-movements")
        movements = list(
            csv.DictReader(io.StringIO(movement_response.content.decode()))
        )
        self.assertTrue(
            any(Decimal(row["quantity"]) == Decimal("-2") for row in movements)
        )
        with patch("apps.reports.operation_views.MAX_EXPORT_ROWS", 1):
            self.assertEqual(self.export("purchase-orders").status_code, 413)
        for kind in ["outstanding-goods", "stock-balances"]:
            self.assertEqual(self.export(kind).status_code, 200)

    def test_html_and_exports_preserve_tenant_isolation_and_snapshot_supplier_names(
        self,
    ):
        other = Tenant.objects.create(name="Other", slug="other")
        Warehouse.objects.create(
            tenant=other,
            created_by=self.owner,
            code="SECRET",
            name="Secret other warehouse",
        )
        self.supplier.name = "Renamed supplier"
        self.supplier.save()
        page = self.client.get(reverse("reports:operations"))
        self.assertContains(page, "Original supplier")
        self.assertContains(page, "Renamed supplier")
        self.assertNotContains(page, "Secret other warehouse")
        self.assertEqual(page.context["stocks"].paginator.count, 3)
        exported = self.export("purchase-orders")
        self.assertIn("Original supplier", exported.content.decode())
        self.assertNotIn("Renamed supplier", exported.content.decode())
        self.assertEqual(StockMovement.objects.count(), 4)

    def test_multi_page_report_preserves_date_and_other_page_filters(self):
        for _ in range(26):
            self.save()
        response = self.client.get(
            reverse("reports:operations"), {"start": "2026-12-03", "opage": "2"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["orders"].number, 2)
        self.assertContains(response, "start=2026-12-03")
        self.assertContains(response, "opage=1")
        self.assertEqual(response.context["orders"].paginator.count, 28)

    def test_stock_age_and_valuation_pagination_preserve_each_other(self):
        items = CatalogItem.objects.bulk_create(
            [
                CatalogItem(
                    tenant=self.tenant,
                    created_by=self.owner,
                    name=f"Unreconciled position {index}",
                    kind="product",
                    unit="pcs",
                )
                for index in range(26)
            ]
        )
        StockBalance.objects.bulk_create(
            [
                StockBalance(
                    tenant=self.tenant,
                    warehouse=self.main,
                    item=item,
                    unit="pcs",
                    quantity=1,
                )
                for item in items
            ]
        )
        response = self.client.get(
            reverse("reports:operations"), {"apage": 2, "vpage": 2}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["stock_aging"].number, 2)
        self.assertEqual(response.context["stock_valuation"].number, 2)
        self.assertContains(response, "apage=1&amp;vpage=2")
        self.assertContains(response, "apage=2&amp;vpage=1")
