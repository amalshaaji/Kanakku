from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.purchasing.models import SupplierBill
from apps.purchasing.test_orders import OrderFixtures
from apps.sales.services import today_for


class PayablesTests(OrderFixtures, TestCase):
    def test_bill_and_partial_payment(self):
        day = today_for(self.tenant).isoformat()
        response = self.client.post(
            reverse("purchasing:bill_create"),
            {
                "supplier": self.supplier.pk,
                "reference": "B-001",
                "bill_date": day,
                "due_date": day,
                "total": "500",
            },
        )
        self.assertEqual(response.status_code, 302)
        bill = SupplierBill.objects.get()
        url = reverse("purchasing:bill_detail", args=[bill.pk])
        data = {"reference": "P-001", "paid_on": day, "amount": "100"}
        self.assertRedirects(self.client.post(url, data), url)
        self.assertContains(self.client.post(url, data), "already recorded")
        self.assertContains(
            self.client.post(url, {**data, "reference": "P-002", "amount": "450"}),
            "within the outstanding balance",
        )
        self.assertEqual(
            self.client.get(url).context["bill"].outstanding, Decimal("400")
        )
        self.assertContains(self.client.get(reverse("purchasing:bills")), "B-001")

        ledger = self.client.get(reverse("reports:general_ledger"))
        self.assertContains(ledger, "P-001")
        self.assertContains(ledger, url)
        supplier_activity = ledger.context["suppliers"]
        self.assertEqual(supplier_activity["billed"], Decimal("500"))
        self.assertEqual(supplier_activity["paid"], Decimal("100"))
        self.assertEqual(supplier_activity["closing"], Decimal("400"))
        credit = {**data, "reference": "CN-001", "kind": "credit", "amount": "50"}
        self.assertRedirects(self.client.post(url, credit), url)
        self.assertContains(self.client.get(url), "Credit note")
        balance = self.client.get(url).context["bill"].outstanding
        activity = self.client.get(reverse("reports:general_ledger")).context[
            "suppliers"
        ]
        self.assertEqual(balance, Decimal("350"))
        self.assertEqual(activity["credited"], Decimal("50"))
        self.assertEqual(activity["paid"], Decimal("100"))
        self.assertEqual(activity["closing"], balance)
