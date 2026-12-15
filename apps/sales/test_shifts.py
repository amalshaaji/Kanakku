import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.payments.services import record_payment, reverse_payment
from apps.sales.test_workflow import FinancialFixtures
from apps.tenants.models import TenantMembership


class ShiftSummaryTests(FinancialFixtures, TestCase):
    def test_shift_totals_include_reversal_and_exclude_another_cashier(self):
        invoice = self.issue(self.draft())

        def collect(cashier, amount, method):
            return record_payment(
                tenant=self.tenant,
                actor=cashier,
                invoice_id=invoice.pk,
                values={"amount": amount, "method": method, "date": self.today},
                key=uuid.uuid4(),
            )

        collect(self.owner, "20.00", "cash")
        payment = collect(self.owner, "5.00", "cash")
        collect(self.owner, "7.00", "upi")
        other = get_user_model().objects.create_user("second-cashier@example.test")
        TenantMembership.objects.create(tenant=self.tenant, user=other, role="staff")
        collect(other, "11.00", "cash")
        reverse_payment(
            tenant=self.tenant,
            actor=self.owner,
            payment_id=payment.pk,
            reason="Returned to customer",
            date=self.today,
            key=uuid.uuid4(),
        )
        response = self.client.post(
            reverse("sales:shift_summary"),
            {
                "day": self.today.isoformat(),
                "opening_cash": "100",
                "counted_cash": "118",
            },
        )
        self.assertContains(response, "Cash shortage")
        summary = response.context["summary"]
        self.assertEqual(summary["expected"], Decimal("120"))
        self.assertEqual(summary["difference"], Decimal("-2"))
        rows = {row["label"]: row for row in summary["rows"]}
        self.assertEqual(rows["Cash"]["collected"], Decimal("25"))
        self.assertEqual(rows["Cash"]["reversed"], Decimal("5"))
        self.assertEqual(rows["UPI"]["net"], Decimal("7"))

    def test_incomplete_shift_window_is_rejected(self):
        response = self.client.post(
            reverse("sales:shift_summary"),
            {"day": self.today.isoformat(), "start": "18:00"},
        )
        self.assertContains(response, "Enter both times")
        self.assertIsNone(response.context["summary"])
