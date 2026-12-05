import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.http import Http404
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.catalog.models import CatalogItem
from apps.inventory import tests as inventory_tests
from apps.inventory.models import (
    MAX_STOCK,
    StockAdjustment,
    StockBalance,
    StockMovement,
)
from apps.inventory.selectors import stock_discrepancies
from apps.inventory.services import adjust_stock, set_reorder_point
from apps.reports.operations import operations_report
from apps.tenants.models import Tenant


class AdjustmentFixtures(inventory_tests.InventoryFixtures):
    def adjust(self, **kwargs):
        return adjust_stock(
            **{
                "tenant": self.tenant,
                "actor": self.owner,
                "warehouse_id": self.main.pk,
                "item_id": self.item.pk,
                "kind": "opening",
                "quantity": "12.3456",
                "reason": "Physical opening count",
                "expected_revision": 0,
                "expected_quantity": "0",
                "expected_unit": self.item.unit,
                "key": uuid.uuid4(),
                **kwargs,
            }
        )

    def count(self, quantity="8", **kwargs):
        row = StockBalance.objects.get(warehouse=self.main, item=self.item)
        return self.adjust(
            **{
                "kind": "stocktake",
                "quantity": quantity,
                "expected_revision": row.revision,
                "expected_quantity": str(row.quantity),
                **kwargs,
            }
        )

    def payload(self, **kwargs):
        return {
            "warehouse": self.main.pk,
            "item": self.item.pk,
            "quantity": "12.3456",
            "reason": "Physical opening count",
            "key": uuid.uuid4(),
            "expected_unit": self.item.unit,
            **kwargs,
        }


class StockAdjustmentTests(AdjustmentFixtures, TestCase):
    def test_opening_stock_and_positive_negative_zero_counts_reconcile(self):
        opening = self.adjust()
        self.assertEqual(self.stock(self.main), Decimal("12.3456"))
        self.assertEqual(opening.difference, Decimal("12.3456"))
        self.assertEqual(StockMovement.objects.get().kind, "opening")
        self.count("15")
        count = self.count("2.0001")
        self.assertEqual(count.difference, Decimal("-12.9999"))
        same = self.count("2.0001")
        self.assertEqual(same.difference, 0)
        self.assertFalse(StockMovement.objects.filter(adjustment=same).exists())
        self.count("0")
        self.assertEqual(self.stock(self.main), 0)
        self.assertEqual(StockBalance.objects.get().revision, 5)
        self.assertEqual(StockAdjustment.objects.count(), 5)
        self.assertEqual(StockMovement.objects.count(), 4)
        self.assertEqual(AuditEvent.objects.filter(action="stock.stocktake").count(), 4)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_opening_can_follow_reorder_setup_but_cannot_repeat_even_at_zero(self):
        set_reorder_point(
            tenant=self.tenant,
            actor=self.owner,
            warehouse_id=self.main.pk,
            item_id=self.item.pk,
            reorder_point="5",
            key=uuid.uuid4(),
        )
        self.adjust()
        self.count("0")
        with self.assertRaisesMessage(ValidationError, "before any stock history"):
            self.adjust(expected_revision=2)
        self.assertEqual(StockAdjustment.objects.count(), 2)
        # Opening stock is specific to a warehouse, not business-wide.
        self.adjust(warehouse_id=self.shop.pk)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_opening_after_receipts_transfers_or_zero_count_is_rejected(self):
        self.receipt()
        self.transfer()
        for wh in (self.main, self.shop):
            row = StockBalance.objects.get(warehouse=wh, item=self.item)
            with self.assertRaisesMessage(ValidationError, "before any stock history"):
                self.adjust(
                    warehouse_id=wh.pk,
                    expected_revision=row.revision,
                    expected_quantity=row.quantity,
                )
        other = CatalogItem.objects.create(
            tenant=self.tenant,
            created_by=self.owner,
            name="Uncounted",
            kind="product",
            unit="pcs",
        )
        self.adjust(kind="stocktake", item_id=other.pk, quantity="0")
        with self.assertRaises(ValidationError):
            self.adjust(item_id=other.pk, expected_revision=1)

    def test_unit_change_after_review_cannot_reinterpret_opening_quantities(self):
        item = CatalogItem.objects.create(
            tenant=self.tenant,
            created_by=self.owner,
            name="New stock product",
            kind="product",
            unit="pcs",
        )
        url = reverse("inventory:opening")
        payload = self.payload(item=item.pk)
        preview = self.client.post(url, payload)
        self.assertEqual(preview.context["form"].initial["expected_unit"], "pcs")
        item.unit = "box"
        item.save(update_fields=["unit"])
        response = self.client.post(
            url,
            {
                **payload,
                "stage": "post",
                "expected_revision": 0,
                "expected_quantity": "0",
                "expected_unit": "pcs",
            },
        )
        self.assertContains(response, "unit changed since review")
        self.assertFalse(StockAdjustment.objects.exists())
        self.assertFalse(StockBalance.objects.exists())

    def test_duplicate_commands_replay_and_changed_payload_is_rejected(self):
        key = uuid.uuid4()
        opening = self.adjust(key=key)
        self.assertEqual(self.adjust(key=key).pk, opening.pk)
        self.count("1")
        self.assertEqual(self.adjust(key=key).pk, opening.pk)
        with self.assertRaises(ValidationError):
            self.adjust(key=key, quantity="2")
        self.assertEqual(StockAdjustment.objects.count(), 2)
        self.assertEqual(self.stock(self.main), 1)

    def test_stock_changes_and_return_to_same_quantity_invalidate_review(self):
        self.receipt()
        row = StockBalance.objects.get(warehouse=self.main, item=self.item)
        self.transfer(quantity="1")
        self.transfer(source_id=self.shop.pk, destination_id=self.main.pk, quantity="1")
        self.assertEqual(self.stock(self.main), row.quantity)
        with self.assertRaisesMessage(ValidationError, "Stock changed since review"):
            self.adjust(
                kind="stocktake",
                expected_revision=row.revision,
                expected_quantity=row.quantity,
            )
        with self.assertRaises(ValidationError):
            self.count(expected_quantity="7")
        self.assertFalse(StockAdjustment.objects.exists())

    def test_invalid_precision_limits_nonfinite_and_reason_are_rejected(self):
        for qty in (
            "-1",
            "0",
            "NaN",
            "Infinity",
            "0.00001",
            "100000000000000",
            True,
            1.25,
            None,
        ):
            with self.subTest(quantity=qty), self.assertRaises(ValidationError):
                self.adjust(quantity=qty)
        for kwargs in (
            {"reason": " "},
            {"reason": "x" * 1001},
            {"reason": None},
            {"kind": "receipt"},
            {"expected_revision": True},
            {"expected_revision": -1},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValidationError):
                self.adjust(**kwargs)
        self.assertFalse(StockAdjustment.objects.exists())
        self.assertFalse(StockBalance.objects.exists())
        self.adjust(quantity=MAX_STOCK)
        self.count("0")
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_foreign_references_and_invalid_products_or_archives_are_rejected(self):
        other = Tenant.objects.create(name="Other", slug="other-counts")
        self.main.tenant = other
        self.main.save()
        with self.assertRaises(Http404):
            self.adjust()
        self.main.tenant = self.tenant
        self.main.save()
        foreign_item = CatalogItem.objects.create(
            tenant=other,
            created_by=self.owner,
            name="Foreign product",
            kind="product",
            unit="pcs",
        )
        with self.assertRaises(Http404):
            self.adjust(item_id=foreign_item.pk)
        for changes in ({"kind": "service"}, {"unit": ""}, {"active": False}):
            original = {key: getattr(self.item, key) for key in changes}
            for key, value in changes.items():
                setattr(self.item, key, value)
            self.item.save()
            with self.assertRaises(ValidationError):
                self.adjust()
            for key, value in original.items():
                setattr(self.item, key, value)
            self.item.save()
        self.main.active = False
        self.main.save()
        with self.assertRaises(Http404):
            self.adjust()
        self.assertFalse(StockAdjustment.objects.exists())

    def test_audit_failure_rolls_back_balance_revision_history_and_command(self):
        with patch("apps.inventory.services.record_event", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.adjust()
        self.assertFalse(StockBalance.objects.exists())
        self.assertFalse(StockAdjustment.objects.exists())
        self.adjust()
        with patch("apps.inventory.services.record_event", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.count("3")
        self.assertEqual(self.stock(self.main), Decimal("12.3456"))
        self.assertEqual(StockBalance.objects.get().revision, 1)
        self.assertEqual(StockAdjustment.objects.count(), 1)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_adjustments_are_immutable_in_models_querysets_and_database(self):
        obj = self.adjust()
        for operation in (
            obj.save,
            obj.delete,
            lambda: StockAdjustment.objects.update(reason="changed"),
            lambda: StockAdjustment.objects.all().delete(),
        ):
            with self.assertRaises(ValidationError):
                operation()
        for statement in (
            "UPDATE inventory_stockadjustment SET reason='changed' WHERE id=%s",
            "DELETE FROM inventory_stockadjustment WHERE id=%s",
        ):
            with self.assertRaises(DatabaseError), transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(statement, [obj.pk])
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_database_rejects_invalid_movement_sources_and_duplicate_opening(self):
        obj = self.adjust()
        base = dict(
            tenant=self.tenant,
            warehouse=self.main,
            item=self.item,
            item_name=self.item.name,
            unit=self.item.unit,
            created_by=self.owner,
        )
        for fields in (
            {"kind": "stocktake", "quantity": "1"},
            {"kind": "opening", "quantity": "-1", "adjustment": obj},
        ):
            with self.assertRaises(IntegrityError), transaction.atomic():
                StockMovement.objects.create(**base, **fields)
        for values in ({"quantity_after": "-1"}, {"reason": ""}, {}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                StockAdjustment.objects.create(
                    **base,
                    **{
                        "kind": "opening",
                        "quantity_before": 0,
                        "quantity_after": 1,
                        "reason": "Duplicate",
                        **values,
                    },
                )

    def test_roles_revoked_membership_csrf_anonymous_and_foreign_reads(self):
        obj = self.adjust()
        detail = reverse("inventory:adjustment_detail", args=[obj.pk])
        for role in ("staff", "viewer"):
            self.membership.role = role
            self.membership.save()
            self.assertEqual(self.client.get(detail).status_code, 200)
            self.assertEqual(
                self.client.get(reverse("inventory:adjustments")).status_code, 200
            )
            for name in ("opening", "stocktake"):
                url = reverse("inventory:" + name)
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, self.payload()).status_code, 403)
            with self.assertRaises(PermissionDenied):
                self.count()
        self.membership.role = "manager"
        self.membership.save()
        self.assertEqual(
            self.client.get(reverse("inventory:stocktake")).status_code, 200
        )
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.owner)
        self.assertEqual(
            csrf.post(reverse("inventory:opening"), self.payload()).status_code, 403
        )
        self.assertEqual(Client().get(detail).status_code, 302)
        self.membership.status = "inactive"
        self.membership.save()
        with self.assertRaises(PermissionDenied):
            self.count()
        self.membership.status = "active"
        self.membership.save()
        other = Tenant.objects.create(name="Other", slug="other-history")
        obj = StockAdjustment.objects.create(
            tenant=other,
            warehouse=self.main,
            item=self.item,
            item_name="Hidden item",
            unit="pcs",
            kind="stocktake",
            quantity_before=0,
            quantity_after=0,
            reason="Hidden reason",
            created_by=self.owner,
        )
        self.assertEqual(
            self.client.get(
                reverse("inventory:adjustment_detail", args=[obj.pk])
            ).status_code,
            404,
        )
        self.assertNotContains(
            self.client.get(reverse("inventory:adjustments")), "Hidden item"
        )

    def test_two_stage_review_posts_exact_snapshot_and_get_never_writes(self):
        url = reverse("inventory:opening")
        data = self.payload()
        self.assertEqual(self.client.get(url).status_code, 200)
        preview = self.client.post(url, data)
        self.assertContains(preview, "Confirm stock adjustment")
        self.assertEqual(preview.context["review"]["difference"], Decimal("12.3456"))
        self.assertFalse(StockAdjustment.objects.exists())
        data.update(stage="post", expected_revision=0, expected_quantity="0")
        response = self.client.post(url, data)
        obj = StockAdjustment.objects.get()
        self.assertRedirects(
            response, reverse("inventory:adjustment_detail", args=[obj.pk])
        )
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(StockAdjustment.objects.count(), 1)
        self.assertContains(self.client.get(reverse("inventory:movements")), str(obj))
        self.assertContains(self.client.get(reverse("inventory:adjustments")), str(obj))

    def test_stale_review_and_missing_snapshot_cannot_post_through_http(self):
        url = reverse("inventory:stocktake")
        self.receipt()
        data = self.payload(quantity="4")
        self.client.post(url, data)
        self.transfer()
        response = self.client.post(
            url,
            {
                **data,
                "stage": "post",
                "expected_revision": 1,
                "expected_quantity": "6",
            },
        )
        self.assertContains(response, "Stock changed since review")
        self.assertNotContains(response, "Confirm stock adjustment")
        response = self.client.post(url, {**data, "stage": "post"})
        self.assertContains(response, "This field is required")
        self.assertFalse(StockAdjustment.objects.exists())

    def test_adjustment_reports_include_posting_business_date_and_signed_csv(self):
        stamp = datetime(2026, 12, 4, 18, 45, tzinfo=UTC)
        with patch("django.utils.timezone.now", return_value=stamp):
            self.adjust()
            self.count("1")
        report = operations_report(self.tenant, {})
        legs = list(report["movements"])
        self.assertEqual(len(legs), 2)
        self.assertTrue(all(leg.posted_at == stamp for leg in legs))
        # The workspace defaults to Asia/Kolkata: this UTC time is on December 5.
        self.assertTrue(all(str(leg.business_date) == "2026-12-05" for leg in legs))
        previous_day = operations_report(self.tenant, {"end": date(2026, 12, 4)})
        self.assertEqual(previous_day["movements"].count(), 0)
        current_day = operations_report(
            self.tenant,
            {
                "start": date(2026, 12, 5),
                "end": date(2026, 12, 5),
            },
        )
        self.assertEqual(current_day["movements"].count(), 2)
        page = self.client.get(reverse("reports:operations"))
        self.assertContains(page, "Opening stock")
        self.assertContains(page, "Stocktake adjustment")
        response = self.client.get(
            reverse("reports:export_operations", args=["stock-movements"])
        )
        self.assertContains(response, "-11.3456")
        self.assertContains(response, "Stocktake adjustment")
        self.assertEqual(stock_discrepancies(self.tenant), [])


class StockAdjustmentConcurrencyTests(AdjustmentFixtures, TransactionTestCase):
    parallel = inventory_tests.InventoryConcurrencyTests.parallel

    def test_competing_counts_cannot_overwrite_each_other(self):
        self.adjust()
        self.assertCountEqual(
            self.parallel(
                lambda: self.adjust(
                    kind="stocktake",
                    quantity="5",
                    expected_revision=1,
                    expected_quantity="12.3456",
                )
            ),
            ["posted", "rejected"],
        )
        self.assertEqual(self.stock(self.main), 5)
        self.assertEqual(StockAdjustment.objects.count(), 2)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_competing_openings_cannot_double_seed_stock(self):
        self.assertCountEqual(
            self.parallel(lambda: self.adjust()), ["posted", "rejected"]
        )
        self.assertEqual(self.stock(self.main), Decimal("12.3456"))
        self.assertEqual(StockAdjustment.objects.count(), 1)
        self.assertEqual(stock_discrepancies(self.tenant), [])
