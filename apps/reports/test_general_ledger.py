from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.sales.test_workflow import FinancialFixtures


class GeneralLedgerTests(FinancialFixtures, TestCase):
    def test_issued_sale_and_receipt_produce_balanced_entries(self):
        invoice = self.issue(self.draft())
        self.pay(invoice, amount="10.00")
        self.draft()
        response = self.client.get(reverse("reports:general_ledger"))
        self.assertContains(response, "Sales general ledger")
        report = response.context["report"]
        accounts = {label: (debit, credit) for label, debit, credit in report["rows"]}
        self.assertEqual(
            accounts["Accounts receivable"], (invoice.total, Decimal("10"))
        )
        self.assertEqual(accounts["Bank transfer"], (Decimal("10"), Decimal("0")))
        self.assertEqual(report["debit_total"], report["credit_total"])
        self.assertEqual(report["debit_total"], invoice.total + Decimal("10"))
