import csv
import uuid
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import CatalogItem
from apps.customers.models import Customer
from apps.inventory.models import SalesDispatch, SalesDispatchLine, StockBalance
from apps.inventory.services import adjust_stock
from apps.inventory.test_dispatches import DispatchFixtures
from apps.reports.profitability import profitability_report
from apps.sales.models import Invoice, InvoiceLine
from apps.tenants.models import Tenant


class ProfitabilityReportTests(DispatchFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.recost("2")
        self.url = reverse("reports:profitability")
        self.export_url = reverse("reports:export_profitability")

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

    def report(self, **filters):
        return profitability_report(self.tenant, filters)

    def product_row(self, **filters):
        return self.report(**filters)["lines"].get(pk=self.goods.pk)

    def credit(self, quantity="1", source=None, day=None, issue=True):
        source = source or self.goods
        day = day or self.today
        with patch("apps.sales.services.today_for", return_value=day):
            note = self.draft(
                data=self.header(
                    kind="credit_note",
                    parent_id=self.invoice.pk,
                    reason="Correction",
                    issue_date=day,
                    due_date=day,
                ),
                lines=[
                    self.line(
                        source_line_id=source.pk,
                        quantity=quantity,
                        unit_price=str(source.unit_price),
                    )
                ],
            )
            return self.issue(note) if issue else note

    def test_margin_uses_before_tax_revenue_and_recorded_dispatch_cost(self):
        self.dispatch(lines=[{"invoice_line_id": self.goods.pk, "quantity": "10"}])
        row = self.product_row()
        self.assertEqual(row.coverage, "complete")
        self.assertEqual(row.net_revenue, 50)
        self.assertEqual(row.dispatch_cost, 20)
        self.assertEqual(row.gross_margin, 30)
        summary = self.report()["summary"]
        self.assertEqual(summary["net_revenue"], 150)
        self.assertEqual(summary["covered_revenue"], 50)
        self.assertEqual(summary["covered_cost"], 20)
        self.assertEqual(summary["covered_margin"], 30)
        self.assertEqual(summary["incomplete_revenue"], 100)
        self.assertEqual(summary["covered_lines"], 1)
        self.assertEqual(summary["incomplete_lines"], 1)

    def test_partial_and_missing_dispatches_do_not_treat_unshipped_stock_as_free(self):
        self.assertEqual(self.product_row().coverage, "pending")
        self.assertIsNone(self.report()["summary"]["covered_margin"])
        self.dispatch()
        row = self.product_row()
        self.assertEqual(row.dispatched_quantity, 4)
        self.assertEqual(row.dispatch_cost, 8)
        self.assertEqual(row.coverage, "pending")
        self.assertIsNone(row.gross_margin)

    def test_multiple_dispatches_and_credits_do_not_multiply_each_other(self):
        self.credit("1")
        self.credit("1")
        self.dispatch()
        self.dispatch()
        row = self.product_row()
        self.assertEqual(row.net_quantity, 8)
        self.assertEqual(row.net_revenue, 40)
        self.assertEqual(row.dispatched_quantity, 8)
        self.assertEqual(row.dispatch_cost, 16)
        self.assertEqual(row.gross_margin, 24)

    def test_unknown_dispatch_cost_is_excluded_even_after_later_recosting(self):
        # Recreate a legacy unknown position without changing posted history.
        StockBalance.objects.filter(warehouse=self.wh).update(
            inventory_value=None, average_unit_cost=None
        )
        self.dispatch(lines=[{"invoice_line_id": self.goods.pk, "quantity": "10"}])
        self.recost("2")
        row = self.product_row()
        self.assertEqual(row.coverage, "unvalued")
        self.assertIsNone(row.dispatch_cost)
        self.assertIsNone(row.gross_margin)
        self.assertIsNone(self.report()["summary"]["covered_margin"])

    def test_missing_movement_is_not_silently_counted_as_zero_cost(self):
        dispatch = SalesDispatch.objects.create(
            tenant=self.tenant,
            invoice=self.invoice,
            warehouse=self.wh,
            reference="LEGACY-NO-LEG",
            dispatched_on=self.today,
            created_by=self.owner,
        )
        SalesDispatchLine.objects.create(
            dispatch=dispatch,
            invoice_line=self.goods,
            item_name=self.product.name,
            unit="pcs",
            quantity=10,
        )
        row = self.product_row()
        self.assertEqual(row.coverage, "unvalued")
        self.assertIsNone(row.dispatch_cost)
        self.assertIsNone(row.gross_margin)

    def test_credit_after_dispatch_needs_physical_return_before_margin_is_available(
        self,
    ):
        sent = self.dispatch(
            lines=[{"invoice_line_id": self.goods.pk, "quantity": "10"}]
        )
        self.credit("1")
        row = self.product_row()
        self.assertEqual(row.net_revenue, 45)
        self.assertEqual(row.coverage, "mismatch")
        self.assertIsNone(row.gross_margin)
        self.reverse(sent)
        row = self.product_row()
        self.assertEqual(row.dispatched_quantity, 0)
        self.assertEqual(row.dispatch_cost, 0)
        self.assertEqual(row.coverage, "pending")
        self.dispatch(lines=[{"invoice_line_id": self.goods.pk, "quantity": "9"}])
        self.assertEqual(self.product_row().gross_margin, 27)

    def test_reversed_unknown_cost_dispatch_does_not_poison_a_new_costed_dispatch(self):
        StockBalance.objects.filter(warehouse=self.wh).update(
            inventory_value=None, average_unit_cost=None
        )
        sent = self.dispatch()
        self.reverse(sent)
        self.recost("2")
        self.dispatch(lines=[{"invoice_line_id": self.goods.pk, "quantity": "10"}])
        self.assertEqual(self.product_row().gross_margin, 30)

    def test_credits_on_debit_notes_reduce_their_own_revenue_without_inventing_cost(
        self,
    ):
        debit = self.issue(
            self.draft(
                data=self.header(
                    kind="debit_note", parent_id=self.invoice.pk, reason="Extra"
                ),
                lines=[
                    self.line(item_id=self.product.pk, quantity="2", unit_price="5")
                ],
            )
        )
        self.credit("1", source=debit.lines.get())
        row = self.report()["lines"].get(invoice=debit)
        self.assertEqual(row.net_quantity, 1)
        self.assertEqual(row.net_revenue, 5)
        self.assertEqual(row.coverage, "debit")
        self.assertIsNone(row.gross_margin)
        self.assertEqual(self.report()["summary"]["net_revenue"], 155)
        self.assertEqual(self.product_row().net_revenue, 50)

    def test_draft_corrections_and_cash_payments_do_not_change_margin(self):
        self.dispatch(lines=[{"invoice_line_id": self.goods.pk, "quantity": "10"}])
        self.credit("1", issue=False)
        self.pay(self.invoice, "10")
        self.assertEqual(self.product_row().net_revenue, 50)
        self.assertEqual(self.product_row().gross_margin, 30)

    def test_original_invoice_dates_select_current_cohort_with_later_corrections(self):
        later = self.today + timedelta(days=10)
        self.credit("2", day=later)
        with patch("apps.inventory.dispatches.today_for", return_value=later):
            self.dispatch(
                dispatched_on=later,
                lines=[{"invoice_line_id": self.goods.pk, "quantity": "8"}],
            )
        row = self.product_row(start=self.today, end=self.today)
        self.assertEqual(row.net_revenue, 40)
        self.assertEqual(row.gross_margin, 24)
        self.assertEqual(self.report(start=later)["lines"].count(), 0)

    def test_zero_cost_is_known_and_negative_margin_is_preserved(self):
        self.recost("0")
        self.dispatch(lines=[{"invoice_line_id": self.goods.pk, "quantity": "10"}])
        self.assertEqual(self.product_row().gross_margin, 50)
        # A second invoice sells at less than the recorded stock cost.
        self.recost("20")
        other = self.issue(
            self.draft(
                lines=[
                    self.line(
                        item_id=self.product.pk,
                        quantity="1",
                        unit_price="5",
                    )
                ]
            )
        )
        self.dispatch(
            invoice_id=other.pk,
            lines=[{"invoice_line_id": other.lines.get().pk, "quantity": "1"}],
        )
        row = self.report()["lines"].get(invoice=other)
        self.assertEqual(row.gross_margin, -15)
        self.assertEqual(row.coverage, "complete")

    def test_fully_credited_undispatched_product_has_zero_revenue_cost_and_margin(self):
        self.credit("10")
        row = self.product_row()
        self.assertEqual(row.net_quantity, 0)
        self.assertEqual(row.net_revenue, 0)
        self.assertEqual(row.gross_margin, 0)
        self.assertEqual(row.coverage, "complete")

    def test_html_csv_use_saved_names_and_filters_ignore_catalog_prices(self):
        self.dispatch(lines=[{"invoice_line_id": self.goods.pk, "quantity": "10"}])
        self.product.name = "Renamed product"
        self.product.price = 999
        self.recost("99")
        self.product.active = False
        self.product.save()
        self.customer.name = "Renamed customer"
        self.customer.save()
        response = self.client.get(self.url, {"item": self.product.pk})
        self.assertContains(response, "Stock product")
        self.assertContains(response, "Aster Labs")
        self.assertEqual(response.context["summary"]["covered_margin"], 30)
        self.assertEqual(response.context["summary"]["net_revenue"], 50)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        exported = self.client.get(self.export_url, {"item": self.product.pk})
        rows = list(csv.DictReader(StringIO(exported.content.decode())))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["gross_margin_estimate_inr"], "30.00")
        self.assertEqual(rows[0]["customer_snapshot"], "Aster Labs")

    def test_discounted_and_rounded_line_amounts_match_issued_snapshots(self):
        self.recost("0.333333")
        invoice = self.issue(
            self.draft(
                lines=[
                    self.line(
                        item_id=self.product.pk, quantity="3", unit_price="0.335"
                    ),
                    self.line(
                        item_id=self.product.pk,
                        quantity="2",
                        unit_price="5",
                        discount="3",
                    ),
                ]
            )
        )
        self.dispatch(
            invoice_id=invoice.pk,
            lines=[
                {"invoice_line_id": line.pk, "quantity": str(line.quantity)}
                for line in invoice.lines.all()
            ],
        )
        rows = list(self.report()["lines"].filter(invoice=invoice).order_by("position"))
        self.assertEqual(str(rows[0].net_revenue), "1.01")
        self.assertEqual(str(rows[0].dispatch_cost), "1.00")
        self.assertEqual(str(rows[0].gross_margin), "0.01")
        self.assertEqual(rows[1].net_revenue, 7)
        self.assertEqual(str(rows[1].dispatch_cost), "0.67")
        self.assertEqual(str(rows[1].gross_margin), "6.33")

    def test_services_and_missing_costs_have_blank_margins_in_csv(self):
        response = self.client.get(self.export_url)
        rows = list(csv.DictReader(StringIO(response.content.decode())))
        self.assertTrue(all(row["gross_margin_estimate_inr"] == "" for row in rows))
        self.assertEqual(rows[1]["coverage"], "Service cost unavailable")
        page = self.client.get(self.url)
        self.assertContains(page, "Unavailable")
        self.assertContains(page, "Service cost unavailable")

    def test_foreign_filters_and_forged_tenant_cannot_expose_other_business(self):
        other = Tenant.objects.create(name="Foreign margins", slug="foreign-margins")
        customer = Customer.objects.create(
            tenant=other, created_by=self.owner, name="SECRET CUSTOMER"
        )
        item = CatalogItem.objects.create(
            tenant=other, created_by=self.owner, name="SECRET ITEM"
        )
        foreign = Invoice.objects.create(
            tenant=other,
            customer=customer,
            issue_date=self.today,
            due_date=self.today,
            created_by=self.owner,
            taxable_total=987654,
            total=987654,
        )
        InvoiceLine.objects.create(
            tenant=other,
            invoice=foreign,
            item=item,
            position=1,
            description="SECRET PRODUCT",
            unit="pcs",
            hsn_sac="8471",
            tax_treatment="exempt",
            tax_rate=0,
            quantity=1,
            unit_price=987654,
            taxable_value=987654,
            taxable_amount=987654,
            total=987654,
        )
        Invoice.objects.filter(pk=foreign.pk).update(
            state="issued",
            number="SECRET-1",
            issued_at=timezone.now(),
            issued_by=self.owner,
        )
        for query in ({"customer": customer.pk}, {"item": item.pk}):
            self.assertEqual(self.client.get(self.url, query).status_code, 400)
            self.assertEqual(self.client.get(self.export_url, query).status_code, 400)
        response = self.client.get(self.url, {"tenant_id": other.pk})
        self.assertContains(response, "Aster Labs")
        self.assertNotContains(response, "SECRET")
        exported = self.client.get(self.export_url)
        self.assertNotContains(exported, "SECRET")
        self.assertNotContains(exported, "987654")
        self.assertEqual(profitability_report(other, {})["lines"].count(), 1)

    def test_invalid_filters_are_rejected_and_never_become_unfiltered_exports(self):
        for filters in (
            {"start": "invalid"},
            {"end": "invalid"},
            {"start": "2026-12-10", "end": "2026-12-01"},
            {"customer": "invalid"},
            {"item": "invalid"},
        ):
            with self.subTest(filters=filters):
                self.assertEqual(self.client.get(self.url, filters).status_code, 400)
                self.assertEqual(
                    self.client.get(self.export_url, filters).status_code, 400
                )

    def test_current_permissions_anonymous_access_get_only_and_private_exports(self):
        for url in (self.url, self.export_url):
            self.assertEqual(Client().get(url).status_code, 302)
            self.assertEqual(self.client.post(url).status_code, 405)
        for role in ("viewer", "staff"):
            self.membership.role = role
            self.membership.save()
            self.assertEqual(self.client.get(self.url).status_code, 200)
            self.assertNotContains(self.client.get(self.url), "Export gross margin CSV")
            self.assertEqual(self.client.get(self.export_url).status_code, 403)
        self.membership.role = "manager"
        self.membership.save()
        response = self.client.get(self.export_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.membership.status = "inactive"
        self.membership.save()
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.get(self.export_url).status_code, 403)

    def test_export_limits_and_formula_safety_preserve_signed_numeric_margins(self):
        # Issuance snapshots the formula-like catalog name.
        self.product.name = "=FORMULA()"
        self.product.save()
        invoice = self.issue(
            self.draft(
                lines=[
                    self.line(
                        item_id=self.product.pk,
                        quantity="1",
                        unit_price="1",
                    )
                ]
            )
        )
        self.dispatch(
            invoice_id=invoice.pk,
            lines=[{"invoice_line_id": invoice.lines.get().pk, "quantity": "1"}],
        )
        response = self.client.get(self.export_url)
        rows = list(csv.DictReader(StringIO(response.content.decode())))
        row = next(row for row in rows if row["source_document"] == invoice.number)
        self.assertEqual(row["item_snapshot"], "'=FORMULA()")
        self.assertEqual(row["gross_margin_estimate_inr"], "-1.00")
        self.assertTrue(row["as_of_utc"])
        with patch("apps.reports.profitability_views.MAX_EXPORT_ROWS", 1):
            self.assertEqual(self.client.get(self.export_url).status_code, 413)

    def test_pagination_preserves_filters_and_query_count_is_bounded(self):
        filters = {"start": self.today.isoformat(), "customer": self.customer.pk}
        with CaptureQueriesContext(connection) as before:
            self.client.get(self.url, filters)
        for _ in range(26):
            self.issue()
        with CaptureQueriesContext(connection) as after:
            response = self.client.get(self.url, filters)
        self.assertEqual(len(before), len(after))
        self.assertEqual(len(response.context["page_obj"]), 25)
        self.assertContains(response, "gpage=2")
        self.assertContains(response, "customer=" + str(self.customer.pk))
        page = self.client.get(self.url, {"gpage": 2})
        self.assertEqual(page.context["page_obj"].number, 2)
        self.assertEqual(len(page.context["page_obj"]), 3)

    def test_empty_filtered_report_has_no_invented_margin(self):
        response = self.client.get(self.url, {"start": self.today + timedelta(days=1)})
        self.assertContains(response, "No issued invoice lines match these filters.")
        self.assertEqual(response.context["summary"]["net_revenue"], 0)
        self.assertIsNone(response.context["summary"]["covered_margin"])
