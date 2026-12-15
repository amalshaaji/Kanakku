from django.test import TestCase
from django.urls import reverse

from apps.reports.models import BankMatch
from apps.sales.test_workflow import FinancialFixtures


class BankReconciliationTests(FinancialFixtures, TestCase):
    def test_bank_receipt_matches_once_and_rejects_wrong_amount(self):
        invoice = self.issue(self.draft())
        payment = self.pay(invoice, amount="10.00")
        data = {
            "account_label": "Operating bank",
            "reference": "BANK-001",
            "statement_date": self.today.isoformat(),
            "amount": "10.00",
            "customer_payment": payment.pk,
        }
        url = reverse("reports:bank_reconciliation")
        self.assertContains(
            self.client.post(url, {**data, "amount": "-10"}),
            "signed statement amount",
        )
        self.assertRedirects(self.client.post(url, data), url)
        self.assertContains(self.client.get(url), invoice.number)
        self.assertEqual(BankMatch.objects.get().customer_payment, payment)
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertEqual(BankMatch.objects.count(), 1)
        self.membership.role = "viewer"
        self.membership.save(update_fields=["role"])
        self.assertEqual(self.client.get(url).status_code, 403)
