import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections
from django.http import Http404
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.catalog.models import CatalogItem
from apps.purchasing.models import PurchaseOrder, PurchaseOrderSequence, Supplier
from apps.purchasing.orders import save_order, transition_order
from apps.tenants.models import Tenant, TenantMembership


class OrderFixtures:
    def setUp(self):
        super().setUp()
        self.owner = get_user_model().objects.create_user("po-owner@example.test")
        self.tenant = Tenant.objects.create(
            name="Purchase business", slug="purchase-business"
        )
        self.membership = TenantMembership.objects.create(
            tenant=self.tenant, user=self.owner, role="owner"
        )
        self.supplier = Supplier.objects.create(
            tenant=self.tenant,
            created_by=self.owner,
            name="Original supplier",
            email="supplier@example.test",
        )
        self.item = CatalogItem.objects.create(
            tenant=self.tenant,
            created_by=self.owner,
            name="Original item",
            kind="product",
            unit="pcs",
            price=100,
        )
        self.data = {
            "supplier_id": self.supplier.pk,
            "order_date": date(2026, 12, 3),
            "expected_on": date(2026, 12, 10),
            "reference": "Quote 1",
            "notes": "Handle with care",
            "delivery_address": "Kochi",
        }
        self.lines = [{"item_id": self.item.pk, "quantity": "3", "unit_price": "0.335"}]
        self.client.force_login(self.owner)

    def save(self, **kwargs):
        return save_order(
            **{
                "tenant": self.tenant,
                "actor": self.owner,
                "data": self.data,
                "lines": self.lines,
                "key": uuid.uuid4(),
                **kwargs,
            }
        )

    def transition(self, order, action="issue", **kwargs):
        return transition_order(
            **{
                "tenant": self.tenant,
                "actor": self.owner,
                "order_id": order.pk,
                "action": action,
                "revision": order.revision,
                "key": uuid.uuid4(),
                **kwargs,
            }
        )


class PurchaseOrderTests(OrderFixtures, TestCase):
    def test_purchase_ledger_filters_dates_and_excludes_drafts(self):
        self.save()
        order = self.transition(self.save())
        page = reverse("reports:purchase_ledger")
        report = self.client.get(page, {"start": order.order_date.isoformat()})
        self.assertContains(report, order.number)
        self.assertEqual(report.context["page_obj"].paginator.count, 1)
        self.assertEqual(report.context["totals"]["issued"], order.total)
        self.assertContains(
            self.client.get(page, {"end": "2026-01-01"}), "No purchase orders"
        )
        export = self.client.get(reverse("reports:export_purchases"))
        self.assertIn(order.number.encode(), b"".join(export.streaming_content))

    def test_server_totals_use_purchase_cost_and_per_line_half_up_rounding(self):
        order = self.save(
            data={**self.data, "total": "999", "currency": "USD"},
            lines=self.lines
            + [{"item_id": self.item.pk, "quantity": "0.1", "unit_price": "0.05"}],
        )
        self.assertEqual(order.total, Decimal("1.02"))
        self.assertEqual(order.currency, "INR")
        self.assertEqual(
            list(order.lines.values_list("total", flat=True)),
            [Decimal("1.01"), Decimal("0.01")],
        )
        self.assertEqual(order.supplier_snapshot["name"], "Original supplier")
        self.assertEqual(order.status, "draft")
        self.assertIsNone(order.number)

    def test_creation_replay_is_idempotent_and_rejects_changed_payload(self):
        key = uuid.uuid4()
        order = self.save(key=key)
        self.assertEqual(self.save(key=key).pk, order.pk)
        self.assertEqual(PurchaseOrder.objects.count(), 1)
        self.assertEqual(AuditEvent.objects.filter(entity_id=order.pk).count(), 1)
        with self.assertRaises(ValidationError):
            self.save(key=key, data={**self.data, "notes": "changed"})

    def test_editing_requires_latest_revision_and_preserves_on_validation_failure(self):
        order = self.save()
        changed = self.save(
            order_id=order.pk, revision=1, lines=[{**self.lines[0], "quantity": "4"}]
        )
        self.assertEqual(changed.revision, 2)
        self.assertEqual(changed.total, Decimal("1.34"))
        for revision, lines in [
            (1, self.lines),
            (2, [{**self.lines[0], "quantity": "-1"}]),
        ]:
            with self.assertRaises(ValidationError):
                self.save(order_id=order.pk, revision=revision, lines=lines)
        order.refresh_from_db()
        self.assertEqual(order.revision, 2)
        self.assertEqual(order.lines.get().quantity, 4)

    def test_nonfinite_precision_bounds_and_empty_or_oversized_lines_are_rejected(self):
        for field, value in [
            ("quantity", "NaN"),
            ("quantity", "Infinity"),
            ("quantity", "0"),
            ("quantity", "1.00001"),
            ("quantity", True),
            ("unit_price", 0.1),
            ("unit_price", "-1"),
            ("unit_price", "10000000000"),
        ]:
            with (
                self.subTest(field=field, value=value),
                self.assertRaises(ValidationError),
            ):
                self.save(lines=[{**self.lines[0], field: value}])
        for lines in [[], self.lines * 101, "invalid", [{}]]:
            with self.assertRaises(ValidationError):
                self.save(lines=lines)
        self.assertFalse(PurchaseOrder.objects.exists())

    def test_dates_and_order_total_overflow_are_rejected(self):
        for data in [
            {**self.data, "order_date": "bad"},
            {**self.data, "expected_on": "2026-12-01"},
        ]:
            with self.assertRaises(ValidationError):
                self.save(data=data)
        with self.assertRaises(ValidationError):
            self.save(
                lines=[
                    {
                        "item_id": self.item.pk,
                        "quantity": "999999.9999",
                        "unit_price": "9999999999.9999",
                    }
                ]
                * 2
            )

    def test_foreign_and_archived_supplier_or_item_cannot_be_saved(self):
        other = Tenant.objects.create(name="Foreign", slug="foreign")
        supplier = Supplier.objects.create(
            tenant=other, created_by=self.owner, name="Hidden"
        )
        item = CatalogItem.objects.create(
            tenant=other, created_by=self.owner, name="Hidden item", kind="product"
        )
        with self.assertRaises(ValidationError):
            self.save(data={**self.data, "supplier_id": supplier.pk})
        with self.assertRaises(ValidationError):
            self.save(lines=[{**self.lines[0], "item_id": item.pk}])
        self.supplier.status = "inactive"
        self.supplier.save()
        with self.assertRaises(ValidationError):
            self.save()
        self.supplier.status = "active"
        self.supplier.save()
        self.item.active = False
        self.item.save()
        with self.assertRaises(ValidationError):
            self.save()

    def test_issued_terms_are_frozen_and_actions_are_idempotent(self):
        order = self.save()
        key = uuid.uuid4()
        self.supplier.name = "Renamed supplier"
        self.supplier.save()
        self.item.name = "Renamed item"
        self.item.price = 999
        self.item.save()
        issued = self.transition(order, key=key)
        self.assertEqual(issued.number, "PO-000001")
        self.assertEqual(self.transition(order, key=key).pk, order.pk)
        self.assertEqual(issued.supplier_snapshot["name"], "Original supplier")
        self.assertEqual(issued.lines.get().description, "Original item")
        self.assertEqual(issued.total, Decimal("1.01"))
        with self.assertRaises(ValidationError):
            self.save(order_id=order.pk, revision=issued.revision)
        with self.assertRaises(ValidationError):
            self.transition(issued)
        cancelkey = uuid.uuid4()
        cancelled = self.transition(
            issued, action="cancel", reason="Supplier unavailable", key=cancelkey
        )
        self.assertEqual(cancelled.status, "cancelled")
        self.assertEqual(cancelled.number, "PO-000001")
        self.assertEqual(
            self.transition(
                issued, action="cancel", reason="Supplier unavailable", key=cancelkey
            ).pk,
            order.pk,
        )
        self.assertEqual(cancelled.lines.count(), 1)
        self.assertEqual(
            AuditEvent.objects.filter(
                entity_id=order.pk, action="purchase_order.issued"
            ).count(),
            1,
        )

    def test_cancel_reason_and_revision_required_and_cancelled_draft_has_no_number(
        self,
    ):
        order = self.save()
        with self.assertRaises(ValidationError):
            self.transition(order, action="cancel")
        with self.assertRaises(ValidationError):
            self.transition(order, revision=999)
        cancelled = self.transition(
            order, action="cancel", reason="Changed requirements"
        )
        self.assertIsNone(cancelled.number)
        self.assertIsNone(cancelled.issued_at)
        self.assertIsNotNone(cancelled.cancelled_at)
        with self.assertRaises(ValidationError):
            self.save(order_id=order.pk, revision=cancelled.revision)

    def test_issue_rechecks_active_supplier_and_items(self):
        order = self.save()
        self.supplier.status = "inactive"
        self.supplier.save()
        with self.assertRaises(ValidationError):
            self.transition(order)
        self.supplier.status = "active"
        self.supplier.save()
        self.item.active = False
        self.item.save()
        with self.assertRaises(ValidationError):
            self.transition(order)
        self.assertFalse(PurchaseOrderSequence.objects.exists())

    def test_audit_failure_rolls_back_draft_issue_and_cancel(self):
        with patch(
            "apps.purchasing.orders.record_event", side_effect=RuntimeError("audit")
        ):
            with self.assertRaises(RuntimeError):
                self.save()
        self.assertFalse(PurchaseOrder.objects.exists())
        order = self.save()
        with patch(
            "apps.purchasing.orders.record_event", side_effect=RuntimeError("audit")
        ):
            with self.assertRaises(RuntimeError):
                self.transition(order)
            with self.assertRaises(RuntimeError):
                self.transition(order, action="cancel", reason="No longer needed")
        order.refresh_from_db()
        self.assertEqual(order.status, "draft")
        self.assertIsNone(order.number)
        self.assertFalse(PurchaseOrderSequence.objects.exists())

    def test_roles_revocation_cross_tenant_and_post_only_actions(self):
        order = self.save()
        for role in ["staff", "viewer"]:
            self.membership.role = role
            self.membership.save()
            self.assertEqual(
                self.client.get(
                    reverse("purchase_orders:detail", args=[order.pk])
                ).status_code,
                200,
            )
            self.assertEqual(
                self.client.get(reverse("purchase_orders:create")).status_code, 403
            )
            with self.assertRaises(PermissionDenied):
                self.transition(order)
        self.membership.role = "manager"
        self.membership.save()
        self.assertEqual(
            self.client.get(reverse("purchase_orders:create")).status_code, 200
        )
        self.assertEqual(
            self.client.get(
                reverse("purchase_orders:issue", args=[order.pk])
            ).status_code,
            405,
        )
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.owner)
        self.assertEqual(
            csrf.post(
                reverse("purchase_orders:issue", args=[order.pk]), {}
            ).status_code,
            403,
        )
        foreign = Tenant.objects.create(name="Other", slug="other")
        order.tenant = foreign
        order.save()
        for name in ["detail", "update", "issue", "cancel"]:
            url = reverse("purchase_orders:" + name, args=[order.pk])
            response = (
                self.client.post(url, {})
                if name in ["issue", "cancel"]
                else self.client.get(url)
            )
            self.assertEqual(response.status_code, 404)
        with self.assertRaises(Http404):
            self.transition(order)
        self.membership.status = "inactive"
        self.membership.save()
        with self.assertRaises(PermissionDenied):
            self.save()

    def test_form_flow_ignores_forged_totals_and_hidden_relation_fields(self):
        payload = {
            "key": uuid.uuid4(),
            "supplier": self.supplier.pk,
            "order_date": "2026-12-03",
            "lines-TOTAL_FORMS": "1",
            "lines-INITIAL_FORMS": "0",
            "lines-MIN_NUM_FORMS": "1",
            "lines-MAX_NUM_FORMS": "100",
            "lines-0-item": self.item.pk,
            "lines-0-quantity": "2",
            "lines-0-unit_price": "12.25",
            "total": "1",
            "status": "issued",
        }
        response = self.client.post(reverse("purchase_orders:create"), payload)
        order = PurchaseOrder.objects.get()
        self.assertRedirects(
            response, reverse("purchase_orders:detail", args=[order.pk])
        )
        self.assertEqual(order.total, Decimal("24.50"))
        self.assertEqual(order.status, "draft")
        self.assertContains(
            self.client.get(
                reverse("purchase_orders:list"), {"q": "Original supplier"}
            ),
            str(order),
        )
        response = self.client.post(
            reverse("purchase_orders:cancel", args=[order.pk]),
            {"key": uuid.uuid4(), "revision": order.revision},
        )
        self.assertEqual(response.status_code, 400)
        order.refresh_from_db()
        self.assertEqual(order.status, "draft")

    def test_state_conflicts_are_shown_even_when_the_original_action_is_hidden(self):
        order = self.transition(self.save())
        response = self.client.post(
            reverse("purchase_orders:issue", args=[order.pk]),
            {"key": uuid.uuid4(), "revision": order.revision},
        )
        self.assertContains(
            response, "Only draft orders can be issued.", status_code=400
        )
        order = self.transition(order, action="cancel", reason="No longer needed")
        response = self.client.post(
            reverse("purchase_orders:cancel", args=[order.pk]),
            {"key": uuid.uuid4(), "revision": order.revision, "reason": "Retry"},
        )
        self.assertContains(
            response, "This order is already cancelled.", status_code=400
        )


class PurchaseOrderConcurrencyTests(OrderFixtures, TransactionTestCase):
    def test_concurrent_issuance_assigns_distinct_numbers_and_retry_creates_one_order(
        self,
    ):
        orders = [self.save(), self.save()]
        barrier = Barrier(2)

        def issue(order):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return self.transition(order).number
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            numbers = list(pool.map(issue, orders))
        self.assertEqual(set(numbers), {"PO-000001", "PO-000002"})
        key = uuid.uuid4()
        barrier = Barrier(2)

        def create(_):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return self.save(key=key).pk
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = list(pool.map(create, range(2)))
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(PurchaseOrder.objects.count(), 3)
