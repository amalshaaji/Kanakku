import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.http import Http404
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils.formats import date_format

from apps.audit.models import AuditEvent
from apps.catalog.models import CatalogItem
from apps.catalog.services import EDITABLE_FIELDS, update_catalog_item
from apps.inventory import tests as inventory_tests
from apps.inventory.dispatches import (
    dispatch_goods,
    invoice_dispatch_lines,
    reverse_dispatch,
)
from apps.inventory.models import (
    MAX_STOCK,
    BatchMovement,
    SalesDispatch,
    SalesDispatchLine,
    SalesDispatchReversal,
    StockBalance,
    StockMovement,
    Warehouse,
)
from apps.inventory.selectors import stock_discrepancies
from apps.inventory.services import adjust_stock, save_warehouse
from apps.reports.operations import operations_report
from apps.sales import test_workflow as financial_tests
from apps.tenants.models import Tenant, TenantMembership


class DispatchFixtures(financial_tests.FinancialFixtures):
    def setUp(self):
        super().setUp()
        self.product = CatalogItem.objects.create(
            tenant=self.tenant,
            created_by=self.owner,
            name="Stock product",
            kind="product",
            unit="pcs",
            price="5",
            hsn_sac="8471",
            tax_treatment="taxable",
            tax_rate="18",
        )
        self.invoice = self.issue(
            self.draft(
                lines=[
                    self.line(item_id=self.product.pk, quantity="10", unit_price="5"),
                    self.line(quantity="1"),
                ]
            )
        )
        self.goods = self.invoice.lines.get(item=self.product)
        self.wh = save_warehouse(
            tenant=self.tenant,
            actor=self.owner,
            values={"code": "MAIN", "name": "Dispatch warehouse"},
            key=uuid.uuid4(),
        )
        self.seed()

    def note(self, parent, kind="credit_note", quantity="0.25"):
        source = parent.lines.first()
        return self.draft(
            data=self.header(
                kind=kind, parent_id=parent.pk, reason="Quantity correction"
            ),
            lines=[
                self.line(
                    source_line_id=source.pk,
                    quantity=quantity,
                    unit_price=source.unit_price,
                )
            ],
        )

    def seed(self, **kwargs):
        return adjust_stock(
            **{
                "tenant": self.tenant,
                "actor": self.owner,
                "warehouse_id": self.wh.pk,
                "item_id": self.product.pk,
                "kind": "opening",
                "quantity": "12",
                "reason": "Initial quantity",
                "expected_revision": 0,
                "expected_quantity": "0",
                "expected_unit": "pcs",
                "key": uuid.uuid4(),
                **kwargs,
            }
        )

    def dispatch(self, **kwargs):
        return dispatch_goods(
            **{
                "tenant": self.tenant,
                "actor": self.owner,
                "invoice_id": self.invoice.pk,
                "warehouse_id": self.wh.pk,
                "dispatched_on": self.today,
                "reference": "SHIP-" + uuid.uuid4().hex[:12],
                "lines": [{"invoice_line_id": self.goods.pk, "quantity": "4"}],
                "goods_dispatched": True,
                "key": uuid.uuid4(),
                **kwargs,
            }
        )

    def reverse(self, obj, **kwargs):
        return reverse_dispatch(
            **{
                "tenant": self.tenant,
                "actor": self.owner,
                "dispatch_id": obj.pk,
                "reason": "All goods returned after mistaken dispatch",
                "goods_returned": True,
                "key": uuid.uuid4(),
                **kwargs,
            }
        )

    def stock(self):
        return StockBalance.objects.get(warehouse=self.wh, item=self.product).quantity

    def payload(self, **kwargs):
        return {
            "warehouse": self.wh.pk,
            "dispatched_on": self.today.isoformat(),
            "reference": "SHIP-UI",
            "notes": "Handle with care",
            "goods_dispatched": "on",
            "key": str(uuid.uuid4()),
            "lines-TOTAL_FORMS": "1",
            "lines-INITIAL_FORMS": "1",
            "lines-MAX_NUM_FORMS": "100",
            "lines-MIN_NUM_FORMS": "0",
            "lines-0-invoice_line_id": str(self.goods.pk),
            "lines-0-quantity": "4",
            **kwargs,
        }


class SalesDispatchTests(DispatchFixtures, TestCase):
    def test_exchange_review_prefills_replacement_for_original_customer(self):
        review = self.client.get(
            reverse("sales:exchange_review", args=[self.invoice.pk])
        )
        self.assertContains(review, "Prepare replacement invoice")
        replacement = self.client.get(
            reverse("sales:create"), {"replacement_for": str(self.invoice.pk)}
        )
        self.assertContains(
            replacement, f"Replacement for invoice {self.invoice.number}."
        )
        self.assertEqual(
            replacement.context["form"].initial["customer"], self.invoice.customer_id
        )

    def test_partial_dispatches_update_stock_progress_without_changing_financials(self):
        total, revision = self.invoice.total, self.invoice.revision
        first = self.dispatch()
        self.dispatch(lines=[{"invoice_line_id": self.goods.pk, "quantity": "6"}])
        self.assertEqual(self.stock(), 2)
        rows = invoice_dispatch_lines(self.invoice)
        self.assertEqual(len(rows), 1)  # service excluded
        self.assertEqual(rows[0].dispatched_quantity, 10)
        self.assertEqual(rows[0].remaining_quantity, 0)
        self.invoice.refresh_from_db()
        self.assertEqual((self.invoice.total, self.invoice.revision), (total, revision))
        self.assertEqual(self.invoice.financials["received"], 0)
        self.assertEqual(first.lines.get().unit, "pcs")
        self.assertEqual(stock_discrepancies(self.tenant), [])
        self.assertEqual(
            AuditEvent.objects.filter(action="stock.dispatched").count(), 2
        )

    def test_duplicate_key_replays_but_changed_payload_and_used_reference_fail(self):
        key = uuid.uuid4()
        obj = self.dispatch(key=key, reference="SHIP-1")
        self.assertEqual(self.dispatch(key=key, reference="SHIP-1").pk, obj.pk)
        with self.assertRaises(ValidationError):
            self.dispatch(key=key, reference="SHIP-2")
        with self.assertRaises(ValidationError):
            self.dispatch(reference=" ship-1 ")
        self.reverse(obj)
        with self.assertRaises(ValidationError):
            self.dispatch(reference="SHIP-1")
        self.assertEqual(self.dispatch(key=key, reference="SHIP-1").pk, obj.pk)
        self.assertEqual(SalesDispatch.objects.count(), 1)
        self.assertEqual(self.stock(), 12)

    def test_insufficient_stock_and_excess_invoice_quantity_rollback(self):
        with self.assertRaisesMessage(ValidationError, "remaining"):
            self.dispatch(lines=[{"invoice_line_id": self.goods.pk, "quantity": "11"}])
        self.seed(
            kind="stocktake", quantity="2", expected_revision=1, expected_quantity="12"
        )
        with self.assertRaisesMessage(ValidationError, "not enough stock"):
            self.dispatch()
        self.assertFalse(SalesDispatch.objects.exists())
        self.assertEqual(self.stock(), 2)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_repeated_product_lines_share_balance_and_entire_dispatch_rolls_back(self):
        invoice = self.issue(
            self.draft(
                lines=[
                    self.line(item_id=self.product.pk, quantity="8"),
                    self.line(item_id=self.product.pk, quantity="8"),
                ]
            )
        )
        lines = [
            {"invoice_line_id": row.pk, "quantity": "8"} for row in invoice.lines.all()
        ]
        with self.assertRaises(ValidationError):
            self.dispatch(invoice_id=invoice.pk, lines=lines)
        self.assertEqual(self.stock(), 12)
        self.assertFalse(SalesDispatch.objects.exists())
        lines[1]["quantity"] = "4"
        self.dispatch(invoice_id=invoice.pk, lines=lines)
        self.assertEqual(self.stock(), 0)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_credits_reduce_dispatch_allowance_without_adding_stock(self):
        obj = self.dispatch()
        self.issue(self.note(self.invoice, quantity="7"))
        self.assertEqual(self.stock(), 8)
        row = invoice_dispatch_lines(self.invoice)[0]
        self.assertEqual(
            (row.credited_quantity, row.dispatched_quantity, row.remaining_quantity),
            (7, 4, 0),
        )
        with self.assertRaises(ValidationError):
            self.dispatch(lines=[{"invoice_line_id": self.goods.pk, "quantity": "1"}])
        self.reverse(obj)
        self.assertEqual(self.stock(), 12)
        self.assertEqual(invoice_dispatch_lines(self.invoice)[0].remaining_quantity, 3)
        self.dispatch(lines=[{"invoice_line_id": self.goods.pk, "quantity": "3"}])
        self.assertEqual(self.stock(), 9)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_draft_credits_do_not_reduce_dispatch_allowance_and_sums_do_not_multiply(
        self,
    ):
        self.note(self.invoice, quantity="1")
        self.assertEqual(invoice_dispatch_lines(self.invoice)[0].remaining_quantity, 10)
        self.issue(self.note(self.invoice, quantity="1"))
        self.issue(self.note(self.invoice, quantity="1"))
        self.dispatch(lines=[{"invoice_line_id": self.goods.pk, "quantity": "2"}])
        self.dispatch(lines=[{"invoice_line_id": self.goods.pk, "quantity": "2"}])
        row = invoice_dispatch_lines(self.invoice)[0]
        self.assertEqual(
            (row.credited_quantity, row.dispatched_quantity, row.remaining_quantity),
            (2, 4, 4),
        )

    def test_services_foreign_and_duplicate_lines_cannot_be_dispatched(self):
        other_invoice = self.issue(
            self.draft(lines=[self.line(item_id=self.product.pk)])
        )
        for lines in (
            [
                {
                    "invoice_line_id": self.invoice.lines.get(item=self.item).pk,
                    "quantity": "1",
                }
            ],
            [{"invoice_line_id": other_invoice.lines.get().pk, "quantity": "1"}],
            [{"invoice_line_id": self.goods.pk, "quantity": "1"}] * 2,
            [{}],
            [],
            "bad",
        ):
            with self.subTest(lines=lines), self.assertRaises(ValidationError):
                self.dispatch(lines=lines)
        self.assertFalse(SalesDispatch.objects.exists())
        self.assertEqual(self.stock(), 12)

    def test_nonfinite_precision_float_bounds_dates_and_confirmation_are_rejected(self):
        for qty in (
            "NaN",
            "Infinity",
            "-1",
            "0",
            "0.00001",
            "10000000000",
            1.1,
            True,
            None,
        ):
            with self.subTest(qty=qty), self.assertRaises(ValidationError):
                self.dispatch(
                    lines=[{"invoice_line_id": self.goods.pk, "quantity": qty}]
                )
        for fields in (
            {"dispatched_on": "bad"},
            {"dispatched_on": self.today - timedelta(days=1)},
            {"dispatched_on": self.today + timedelta(days=1)},
            {"reference": " "},
            {"reference": "x" * 101},
            {"reference": "ß" * 100},
            {"goods_dispatched": False},
            {"goods_dispatched": 1},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                self.dispatch(**fields)
        self.assertFalse(SalesDispatch.objects.exists())

    def test_drafts_and_correction_documents_cannot_be_dispatch_sources(self):
        for invoice in (self.draft(), self.issue(self.note(self.invoice))):
            with self.assertRaises(Http404):
                self.dispatch(invoice_id=invoice.pk)
        other = Tenant.objects.create(name="Other", slug="other-dispatch")
        wh = Warehouse.objects.create(
            tenant=other, code="OTHER", name="Other", created_by=self.owner
        )
        with self.assertRaises(Http404):
            self.dispatch(warehouse_id=wh.pk)
        self.wh.active = False
        self.wh.save()
        with self.assertRaises(Http404):
            self.dispatch()
        self.wh.active = True
        self.wh.save()
        self.product.active = False
        self.product.save()
        with self.assertRaises(ValidationError):
            self.dispatch()
        self.product.active = True
        self.product.unit = "box"
        self.product.save()
        with self.assertRaisesMessage(ValidationError, "unit differs"):
            self.dispatch()
        self.assertFalse(SalesDispatch.objects.exists())

    def test_reversal_requires_physical_return_and_restores_stock_once(self):
        obj = self.dispatch()
        key = uuid.uuid4()
        for fields in (
            {"goods_returned": False},
            {"goods_returned": 1},
            {"reason": " "},
        ):
            with self.assertRaises(ValidationError):
                self.reverse(obj, **fields)
        self.reverse(obj, key=key)
        self.assertEqual(self.reverse(obj, key=key).pk, obj.pk)
        with self.assertRaises(ValidationError):
            self.reverse(obj)
        self.assertEqual(self.stock(), 12)
        self.assertEqual(invoice_dispatch_lines(self.invoice)[0].remaining_quantity, 10)
        self.assertEqual(SalesDispatchReversal.objects.count(), 1)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_exchange_estimates_difference_using_returned_quantity(self):
        dispatch = self.dispatch()
        line = dispatch.lines.get()
        self.reverse(dispatch, quantities={str(line.pk): "1"})
        replacement = self.issue(
            self.draft(
                lines=[
                    self.line(item_id=self.product.pk, quantity="1", unit_price="10"),
                ]
            )
        )
        response = self.client.get(
            reverse("sales:exchange_review", args=[self.invoice.pk]),
            {"dispatch": dispatch.pk, "replacement": replacement.pk},
        )
        self.assertContains(response, "Price difference to collect")
        self.assertEqual(str(response.context["estimate"]["returned_total"]), "5.90")
        self.assertEqual(str(response.context["estimate"]["amount"]), "5.90")
        url = reverse("sales:exchange_review", args=[self.invoice.pk])
        data = {
            "dispatch": dispatch.pk,
            "replacement": replacement.pk,
            "expected_difference": "5.90",
            "reference": "receipt-42",
            "confirmed": "on",
        }
        self.assertContains(
            self.client.post(url, {**data, "expected_difference": "1.00"}),
            "The difference changed.",
        )
        self.assertRedirects(self.client.post(url, data), url)
        self.assertContains(self.client.get(url), "receipt-42")
        self.assertContains(self.client.post(url, data), "already has a settlement.")

    def test_dispatch_allocates_earliest_expiry_and_return_restores_batch(self):
        from apps.inventory.services import receive_goods
        from apps.purchasing.models import Supplier
        from apps.purchasing.orders import save_order, transition_order

        supplier = Supplier.objects.create(
            tenant=self.tenant, name="Sample supplier", created_by=self.owner
        )
        order = save_order(
            tenant=self.tenant,
            actor=self.owner,
            key=uuid.uuid4(),
            data={
                "supplier_id": supplier.pk,
                "order_date": self.today,
                "delivery_address": "Warehouse",
            },
            lines=[{"item_id": self.product.pk, "quantity": "8", "unit_price": "3"}],
        )
        order = transition_order(
            tenant=self.tenant,
            actor=self.owner,
            key=uuid.uuid4(),
            action="issue",
            order_id=order.pk,
            revision=order.revision,
        )
        for label, days in (("LATER", 60), ("SOON", 7)):
            receive_goods(
                tenant=self.tenant,
                actor=self.owner,
                order_id=order.pk,
                warehouse_id=self.wh.pk,
                received_on=self.today,
                reference=label,
                lines=[
                    {
                        "order_line_id": order.lines.get().pk,
                        "quantity": "4",
                        "batch_code": label,
                        "expires_on": self.today + timedelta(days=days),
                    }
                ],
                key=uuid.uuid4(),
            )
        dispatch = self.dispatch()
        allocation = BatchMovement.objects.get(
            movement__dispatch_line__dispatch=dispatch
        )
        self.assertEqual(allocation.receipt_line.batch_code, "SOON")
        self.assertEqual(allocation.quantity, -4)
        self.reverse(dispatch, quantities={str(dispatch.lines.get().pk): "1"})
        returned = BatchMovement.objects.get(
            movement__dispatch_line__dispatch=dispatch,
            movement__kind="dispatch_reverse",
        )
        self.assertEqual(returned.receipt_line_id, allocation.receipt_line_id)
        self.assertEqual(returned.quantity, 1)
        detail = self.client.get(
            reverse("inventory:dispatch_detail", args=[dispatch.pk])
        )
        self.assertContains(detail, "Batch history")
        self.assertContains(detail, "<td>Returned</td>", html=True)
        self.assertContains(detail, "-4 pcs")

    def test_partial_return_and_full_reversal_restore_only_remaining_stock(self):
        obj = self.dispatch()
        line = obj.lines.get()
        url = reverse("inventory:dispatch_reverse", args=[obj.pk])
        data = {
            "key": uuid.uuid4(),
            "reason": "Returned one item",
            "goods_returned": "on",
            "mode": "partial",
            f"return_{line.pk}": "1",
        }
        self.assertRedirects(
            self.client.post(url, data),
            reverse("inventory:dispatch_detail", args=[obj.pk]),
        )
        self.assertEqual(self.stock(), 9)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(self.stock(), 9)
        self.assertEqual(invoice_dispatch_lines(self.invoice)[0].remaining_quantity, 7)
        self.assertEqual(stock_discrepancies(self.tenant), [])
        with self.assertRaises(ValidationError):
            self.reverse(obj, quantities={str(line.pk): "4"})
        self.reverse(obj)
        self.assertEqual(self.stock(), 12)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_reversal_preserves_original_names_and_allows_archived_products(self):
        obj = self.dispatch()
        self.product.name = "Renamed"
        self.product.active = False
        self.product.save()
        self.reverse(obj)
        legs = StockMovement.objects.filter(dispatch_line__dispatch=obj)
        self.assertEqual(
            set(legs.values_list("item_name", flat=True)), {"Stock product"}
        )
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_reversal_rejects_archived_warehouse_and_overflow_atomically(self):
        obj = self.dispatch()
        self.seed(
            kind="stocktake", quantity="0", expected_revision=2, expected_quantity="8"
        )
        self.wh.active = False
        self.wh.save()
        with self.assertRaises(Http404):
            self.reverse(obj)
        self.wh.active = True
        self.wh.save()
        self.seed(
            kind="stocktake",
            quantity=MAX_STOCK,
            expected_revision=3,
            expected_quantity="0",
        )
        with self.assertRaises(ValidationError):
            self.reverse(obj)
        self.assertFalse(SalesDispatchReversal.objects.exists())
        self.assertEqual(self.stock(), Decimal(MAX_STOCK))
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_audit_failure_rolls_back_dispatch_reversal_and_revisions(self):
        with patch("apps.inventory.services.record_event", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.dispatch()
        self.assertFalse(SalesDispatch.objects.exists())
        self.assertEqual(self.stock(), 12)
        obj = self.dispatch()
        with patch("apps.inventory.services.record_event", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.reverse(obj)
        self.assertFalse(SalesDispatchReversal.objects.exists())
        self.assertEqual(self.stock(), 8)
        self.assertEqual(StockBalance.objects.get().revision, 2)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_immutable_dispatch_documents_lines_and_reversals(self):
        obj = self.dispatch()
        self.reverse(obj)
        for row in (obj, obj.lines.get(), obj.reversal):
            for operation in (
                row.save,
                row.delete,
                lambda row=row: type(row).objects.filter(pk=row.pk).update(),
                lambda row=row: type(row).objects.filter(pk=row.pk).delete(),
            ):
                with self.assertRaises(ValidationError):
                    operation()
            for sql in (
                f"DELETE FROM {row._meta.db_table} WHERE id=%s",
                f"UPDATE {row._meta.db_table} SET id=id WHERE id=%s",
            ):
                with self.assertRaises(DatabaseError), transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute(sql, [row.pk])

    def test_permissions_tenant_reads_csrf_and_post_only_reversal(self):
        obj = self.dispatch()
        detail = reverse("inventory:dispatch_detail", args=[obj.pk])
        create = reverse("inventory:dispatch_create", args=[self.invoice.pk])
        undo = reverse("inventory:dispatch_reverse", args=[obj.pk])
        for role in ("staff", "viewer"):
            self.membership.role = role
            self.membership.save()
            self.assertEqual(self.client.get(detail).status_code, 200)
            self.assertEqual(
                self.client.get(reverse("inventory:dispatches")).status_code, 200
            )
            self.assertEqual(self.client.get(create).status_code, 403)
            self.assertEqual(self.client.post(create, self.payload()).status_code, 403)
            self.assertEqual(self.client.post(undo, {}).status_code, 403)
            self.assertNotContains(
                self.client.get(reverse("sales:detail", args=[self.invoice.pk])),
                "Dispatch goods",
            )
            with self.assertRaises(PermissionDenied):
                self.dispatch()
            with self.assertRaises(PermissionDenied):
                self.reverse(obj)
        self.membership.role = "manager"
        self.membership.save()
        self.assertEqual(self.client.get(create).status_code, 200)
        self.assertEqual(self.client.get(undo).status_code, 405)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.owner)
        self.assertEqual(csrf.post(create, self.payload()).status_code, 403)
        self.assertEqual(Client().get(detail).status_code, 302)
        self.membership.status = "inactive"
        self.membership.save()
        with self.assertRaises(PermissionDenied):
            self.dispatch()

    def test_another_business_cannot_read_post_or_reverse_our_dispatches(self):
        obj = self.dispatch()
        other = Tenant.objects.create(name="Other dispatch business", slug="other-send")
        user = get_user_model().objects.create_user("other-send@example.test")
        TenantMembership.objects.create(tenant=other, user=user, role="owner")
        client = Client()
        client.force_login(user)
        for url in (
            reverse("inventory:dispatch_detail", args=[obj.pk]),
            reverse("inventory:dispatch_create", args=[self.invoice.pk]),
        ):
            self.assertEqual(client.get(url).status_code, 404)
        self.assertEqual(
            client.post(
                reverse("inventory:dispatch_reverse", args=[obj.pk]),
                {
                    "key": uuid.uuid4(),
                    "reason": "Forged return",
                    "goods_returned": "on",
                },
            ).status_code,
            404,
        )
        self.assertNotContains(
            client.get(reverse("inventory:dispatches")), obj.reference
        )
        with self.assertRaises(Http404):
            self.dispatch(tenant=other, actor=user)
        with self.assertRaises(Http404):
            self.reverse(obj, tenant=other, actor=user)
        self.assertEqual(self.stock(), 8)
        self.assertFalse(SalesDispatchReversal.objects.exists())

    def test_reconciliation_detects_dispatch_documents_with_missing_movements(self):
        obj = SalesDispatch.objects.create(
            tenant=self.tenant,
            invoice=self.invoice,
            warehouse=self.wh,
            created_by=self.owner,
            reference="INCOMPLETE",
            dispatched_on=self.today,
        )
        SalesDispatchLine.objects.create(
            dispatch=obj,
            invoice_line=self.goods,
            item_name=self.product.name,
            unit="pcs",
            quantity="1",
        )
        self.assertTrue(
            any("Dispatch line" in error for error in stock_discrepancies(self.tenant))
        )

    def test_http_dispatch_progress_reverse_and_idempotent_post(self):
        url = reverse("inventory:dispatch_create", args=[self.invoice.pk])
        data = self.payload()
        response = self.client.post(url, data)
        obj = SalesDispatch.objects.get()
        self.assertRedirects(
            response, reverse("inventory:dispatch_detail", args=[obj.pk])
        )
        self.assertEqual(self.client.post(url, data).status_code, 302)
        page = self.client.get(reverse("sales:detail", args=[self.invoice.pk]))
        self.assertContains(page, "Invoice dispatch progress")
        self.assertContains(page, str(obj))
        self.assertEqual(page.context["dispatch_lines"][0].remaining_quantity, 6)
        self.assertContains(self.client.get(reverse("inventory:movements")), str(obj))
        reverse_url = reverse("inventory:dispatch_reverse", args=[obj.pk])
        self.assertEqual(
            self.client.post(
                reverse_url, {"key": uuid.uuid4(), "reason": "returned"}
            ).status_code,
            400,
        )
        response = self.client.post(
            reverse_url,
            {"key": uuid.uuid4(), "reason": "returned", "goods_returned": "on"},
        )
        self.assertRedirects(
            response, reverse("inventory:dispatch_detail", args=[obj.pk])
        )
        self.assertEqual(self.stock(), 12)

    def test_database_guards_reject_cross_scope_lines_reversal_and_movement(self):
        obj = self.dispatch()
        line = obj.lines.get()
        other_invoice = self.issue(
            self.draft(lines=[self.line(item_id=self.product.pk)])
        )
        other = Tenant.objects.create(name="Hidden", slug="hidden-dispatch")
        for create in (
            lambda: SalesDispatch.objects.create(
                tenant=other,
                invoice=self.invoice,
                warehouse=self.wh,
                created_by=self.owner,
                reference="BAD",
                dispatched_on=self.today,
            ),
            lambda: SalesDispatchLine.objects.create(
                dispatch=obj,
                invoice_line=other_invoice.lines.get(),
                item_name="bad",
                unit="pcs",
                quantity="1",
            ),
            lambda: SalesDispatchReversal.objects.create(
                tenant=other,
                dispatch=obj,
                created_by=self.owner,
                reason="bad",
                goods_returned=True,
            ),
            lambda: StockMovement.objects.create(
                tenant=other,
                warehouse=self.wh,
                item=self.product,
                item_name=line.item_name,
                unit="pcs",
                kind="dispatch_reverse",
                quantity="4",
                dispatch_line=line,
                created_by=self.owner,
            ),
        ):
            with self.assertRaises(IntegrityError), transaction.atomic():
                create()
        self.assertEqual(self.stock(), 8)
        self.assertFalse(SalesDispatchReversal.objects.exists())

    def test_dated_reports_csv_and_reconciliation_include_dispatch_and_return(self):
        stamp = datetime.combine(
            self.today, datetime.min.time(), ZoneInfo(self.tenant.timezone)
        ).astimezone(UTC) + timedelta(minutes=15)
        with patch("django.utils.timezone.now", return_value=stamp):
            obj = self.dispatch()
        with patch("django.utils.timezone.now", return_value=stamp + timedelta(days=1)):
            self.reverse(obj)
        report = operations_report(self.tenant, {})
        legs = list(report["movements"].filter(dispatch_line__isnull=False))
        self.assertEqual(
            {row.kind: str(row.business_date) for row in legs},
            {
                "dispatch": str(self.today),
                "dispatch_reverse": str(self.today + timedelta(days=1)),
            },
        )
        export = self.client.get(
            reverse("reports:export_operations", args=["stock-movements"])
        )
        self.assertContains(export, "Sales dispatch")
        self.assertContains(export, "Dispatch reversal")
        self.assertContains(export, str(obj.pk))
        self.assertContains(export, "-4.0000")
        detail = self.client.get(reverse("inventory:dispatch_detail", args=[obj.pk]))
        self.assertContains(detail, "Recorded (Asia/Kolkata)")
        self.assertContains(detail, date_format(self.today, "N j, Y"))
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_changed_catalog_unit_requires_draft_review_before_issuance(self):
        item = CatalogItem.objects.create(
            tenant=self.tenant,
            created_by=self.owner,
            name="Unit review product",
            kind="product",
            unit="pcs",
            price="5",
            hsn_sac="8471",
            tax_treatment="taxable",
            tax_rate="18",
        )
        draft = self.draft(lines=[self.line(item_id=item.pk)])
        values = {key: getattr(item, key) for key in EDITABLE_FIELDS}
        update_catalog_item(
            tenant=self.tenant,
            actor=self.owner,
            item_id=item.pk,
            values={**values, "unit": "box"},
        )
        with self.assertRaisesMessage(ValidationError, "Edit and review the draft"):
            self.issue(draft)
        draft.refresh_from_db()
        self.assertEqual(draft.state, "draft")
        self.assertIsNone(draft.number)

    def test_catalog_type_and_unit_are_locked_after_issued_invoice(self):
        for fields in ({"unit": "box"}, {"kind": "service"}):
            values = {key: getattr(self.product, key) for key in EDITABLE_FIELDS}
            with self.assertRaisesMessage(ValidationError, "issued sales document"):
                update_catalog_item(
                    tenant=self.tenant,
                    actor=self.owner,
                    item_id=self.product.pk,
                    values={**values, **fields},
                )


class SalesDispatchConcurrencyTests(DispatchFixtures, TransactionTestCase):
    parallel = inventory_tests.InventoryConcurrencyTests.parallel

    def test_competing_dispatches_cannot_overship_invoice(self):
        self.assertCountEqual(
            self.parallel(
                lambda: self.dispatch(
                    lines=[{"invoice_line_id": self.goods.pk, "quantity": "6"}]
                )
            ),
            ["posted", "rejected"],
        )
        self.assertEqual(self.stock(), 6)
        self.assertEqual(SalesDispatch.objects.count(), 1)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_competing_dispatches_cannot_overdraw_shared_stock(self):
        self.seed(
            kind="stocktake", quantity="5", expected_revision=1, expected_quantity="12"
        )
        self.assertCountEqual(
            self.parallel(lambda: self.dispatch()), ["posted", "rejected"]
        )
        self.assertEqual(self.stock(), 1)
        self.assertEqual(stock_discrepancies(self.tenant), [])

    def test_competing_reversals_restore_goods_only_once(self):
        obj = self.dispatch()
        self.assertCountEqual(
            self.parallel(lambda: self.reverse(obj)), ["posted", "rejected"]
        )
        self.assertEqual(self.stock(), 12)
        self.assertEqual(SalesDispatchReversal.objects.count(), 1)
