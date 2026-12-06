"""Opt-in real dump/restore check; creates only a UUID-named local test database."""

import json
import os
import sys
import uuid
from unittest import skipUnless
from urllib.parse import quote

import psycopg
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone
from psycopg import sql
from scripts.restore_drill import drill, run

from apps.billing.models import (
    BillingEvent,
    BillingMaintenance,
    BillingPlan,
    CheckoutOrder,
    PlanSelection,
    Subscription,
)
from apps.catalog.models import CatalogItem
from apps.inventory.dispatches import dispatch_goods, reverse_dispatch
from apps.inventory.models import StockBalance
from apps.inventory.services import (
    adjust_stock,
    receive_goods,
    reverse_receipt,
    save_warehouse,
    set_reorder_point,
    transfer_stock,
)
from apps.payments.services import reverse_payment
from apps.purchasing.models import Supplier
from apps.purchasing.orders import save_order, transition_order
from apps.sales.models import Invoice
from apps.sales.services import issue_invoice, save_draft, today_for
from apps.sales.test_workflow import FinancialFixtures
from apps.tenants.models import PilotOnboarding


def seed_billing_history(tenant, actor):
    supplier = Supplier.objects.create(
        tenant=tenant, created_by=actor, name="Restore supplier"
    )
    item = CatalogItem.objects.create(
        tenant=tenant,
        created_by=actor,
        name="Restore purchase item",
        kind="product",
        unit="box",
    )
    order = save_order(
        tenant=tenant,
        actor=actor,
        data={"supplier_id": supplier.pk, "order_date": "2026-12-03"},
        lines=[{"item_id": item.pk, "quantity": "3", "unit_price": "12.345"}],
        key=uuid.uuid4(),
    )
    transition_order(
        tenant=tenant,
        actor=actor,
        order_id=order.pk,
        action="issue",
        revision=order.revision,
        key=uuid.uuid4(),
    )
    main = save_warehouse(
        tenant=tenant,
        actor=actor,
        values={"code": "MAIN", "name": "Main warehouse"},
        key=uuid.uuid4(),
    )
    shop = save_warehouse(
        tenant=tenant,
        actor=actor,
        values={"code": "SHOP", "name": "Shop warehouse"},
        key=uuid.uuid4(),
    )
    line = order.lines.get()
    receipt_values = dict(
        tenant=tenant,
        actor=actor,
        order_id=order.pk,
        warehouse_id=main.pk,
        received_on="2026-12-03",
        lines=[{"order_line_id": line.pk, "quantity": "3"}],
    )
    receipt = receive_goods(**receipt_values, reference="RESTORE-1", key=uuid.uuid4())
    transfer_values = dict(tenant=tenant, actor=actor, item_id=item.pk, quantity="1")
    transfer_stock(
        **transfer_values, source_id=main.pk, destination_id=shop.pk, key=uuid.uuid4()
    )
    transfer_stock(
        **transfer_values, source_id=shop.pk, destination_id=main.pk, key=uuid.uuid4()
    )
    reverse_receipt(
        tenant=tenant,
        actor=actor,
        receipt_id=receipt.pk,
        reason="Corrected delivery note",
        key=uuid.uuid4(),
    )
    receive_goods(**receipt_values, reference="RESTORE-CORRECTED", key=uuid.uuid4())
    transfer_stock(
        **transfer_values, source_id=main.pk, destination_id=shop.pk, key=uuid.uuid4()
    )
    set_reorder_point(
        tenant=tenant,
        actor=actor,
        warehouse_id=main.pk,
        item_id=item.pk,
        reorder_point="2",
        key=uuid.uuid4(),
    )
    # Keep opening, decrease and no-change counts in both real restore drills.
    extra = CatalogItem.objects.create(
        tenant=tenant,
        created_by=actor,
        name="Opening restore item",
        kind="product",
        unit="pcs",
        price="5",
        hsn_sac="8471",
        tax_treatment="taxable",
        tax_rate="18",
    )
    for kind, quantity in (("opening", "5"), ("stocktake", "3"), ("stocktake", "3")):
        row = StockBalance.objects.filter(warehouse=main, item=extra).first()
        adjust_stock(
            tenant=tenant,
            actor=actor,
            warehouse_id=main.pk,
            item_id=extra.pk,
            kind=kind,
            quantity=quantity,
            reason="Restore count evidence",
            expected_revision=row.revision if row else 0,
            expected_quantity=row.quantity if row else "0",
            expected_unit=extra.unit,
            unit_cost="2.25" if kind == "opening" else None,
            key=uuid.uuid4(),
        )
    source = Invoice.objects.filter(
        tenant=tenant, kind="invoice", state="issued"
    ).first()
    day = today_for(tenant)
    sale = save_draft(
        tenant=tenant,
        actor=actor,
        data={
            "customer_id": source.customer_id,
            "issue_date": day,
            "due_date": day,
            "buyer_state": source.buyer_state,
            "place_of_supply": source.place_of_supply,
            "supply_type": source.supply_type,
            "delivery_address": source.delivery_address,
            "supported_supply": True,
        },
        lines=[{"item_id": extra.pk, "quantity": "2", "unit_price": "5"}],
        key=uuid.uuid4(),
    )
    issue_invoice(
        tenant=tenant,
        actor=actor,
        invoice_id=sale.pk,
        revision=sale.revision,
        key=uuid.uuid4(),
    )
    shipment = dict(
        tenant=tenant,
        actor=actor,
        invoice_id=sale.pk,
        warehouse_id=main.pk,
        dispatched_on=day,
        goods_dispatched=True,
        lines=[{"invoice_line_id": sale.lines.get().pk, "quantity": "1"}],
    )
    sent = dispatch_goods(**shipment, reference="RESTORE-DISPATCH-1", key=uuid.uuid4())
    reverse_dispatch(
        tenant=tenant,
        actor=actor,
        dispatch_id=sent.pk,
        reason="Goods physically returned",
        goods_returned=True,
        key=uuid.uuid4(),
    )
    dispatch_goods(**shipment, reference="RESTORE-DISPATCH-2", key=uuid.uuid4())
    plan = BillingPlan.objects.create(
        code="restore-test",
        name="Synthetic restore plan",
        amount_paise=100,
        billing_cycles=12,
        razorpay_plan_id="plan_Restore",
    )
    Subscription.objects.create(
        tenant=tenant,
        plan=plan,
        provider_id="sub_Restore",
        status="created",
        cancellation_requested_at=timezone.now(),
        cancellation_confirmed_at=timezone.now(),
        cancellation_effective_at=timezone.now(),
    )
    BillingMaintenance.objects.create(
        mode="test",
        started_at=timezone.now(),
        finished_at=timezone.now(),
        succeeded_at=timezone.now(),
    )
    PlanSelection.objects.create(tenant=tenant, plan=plan, selected_by=actor)
    CheckoutOrder.objects.create(
        tenant=tenant,
        plan=plan,
        actor=actor,
        mode="test",
        amount=100,
        provider_id="order_Restore",
        payment_id="pay_Restore",
        signature_verified_at=timezone.now(),
        paid_at=timezone.now(),
    )
    BillingEvent.objects.create(
        mode="test",
        provider_event_id="evt_Restore",
        provider_subscription_id="sub_Restore",
        event_type="subscription.created",
        body_sha256="0" * 64,
    )


@skipUnless(
    os.environ.get("RUN_FINANCIAL_RESTORE") == "1", "Opt-in local restore drill"
)
class FinancialRestoreTests(FinancialFixtures, TransactionTestCase):
    def test_nonempty_financial_ledger_survives_real_dump_and_restore(self):
        params = connection.get_connection_params()
        # Never create/drop databases on a hosted or production connection.
        self.assertIn(params.get("host"), {"localhost", "127.0.0.1", "::1"})
        self.assertTrue(params["dbname"].startswith("test_"))
        target_name = "test_restore_" + uuid.uuid4().hex

        def database_url(name):
            user = quote(str(params.get("user", "")), safe="")
            password = quote(str(params.get("password", "")), safe="")
            host = params["host"]
            if ":" in host:
                host = f"[{host}]"
            return (
                f"postgresql://{user}:{password}@{host}:"
                f"{params.get('port') or 5432}/{quote(name, safe='')}"
            )

        source = database_url(params["dbname"])
        target = database_url(target_name)
        invoice = self.issue()
        first = self.pay(invoice, "50.00")
        self.pay(invoice, "68.00")
        reverse_payment(
            tenant=self.tenant,
            actor=self.owner,
            payment_id=first.pk,
            reason="Synthetic restore correction",
            date=self.today,
            key=uuid.uuid4(),
        )
        self.issue(self.note(invoice))
        PilotOnboarding.objects.create(
            tenant=self.tenant, reviewed_at=timezone.now(), reviewed_by=self.owner
        )
        existing_plan_count = BillingPlan.objects.count()
        seed_billing_history(self.tenant, self.owner)
        env = {**os.environ, "DATABASE_URL": source, "RESTORE_DATABASE_URL": target}
        with psycopg.connect(source, autocommit=True) as admin:
            admin.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target_name))
            )
            try:
                result = drill(env, pg_bin=os.environ.get("RESTORE_PG_BIN", ""))
                self.assertEqual(result["status"], "verified")
                tables = result["manifest"]["tables"]
                for label, count in {
                    "sales.Invoice": 3,
                    "sales.InvoiceLine": 3,
                    "payments.Payment": 2,
                    "payments.PaymentReversal": 1,
                    "tenants.PilotOnboarding": 1,
                    "billing.BillingPlan": existing_plan_count + 1,
                    "billing.Subscription": 1,
                    "billing.PlanSelection": 1,
                    "purchasing.Supplier": 1,
                    "purchasing.PurchaseOrder": 1,
                    "purchasing.PurchaseOrderLine": 1,
                    "purchasing.PurchaseOrderSequence": 1,
                    "inventory.Warehouse": 2,
                    "inventory.StockBalance": 3,
                    "inventory.GoodsReceipt": 2,
                    "inventory.GoodsReceiptLine": 2,
                    "inventory.StockTransfer": 3,
                    "inventory.StockMovement": 14,
                    "inventory.StockAdjustment": 3,
                    "inventory.SalesDispatch": 2,
                    "inventory.SalesDispatchLine": 2,
                    "inventory.SalesDispatchReversal": 1,
                    "billing.CheckoutOrder": 1,
                    "billing.BillingEvent": 1,
                    "billing.BillingMaintenance": 1,
                }.items():
                    self.assertEqual(tables[label]["count"], count)
                self.assertGreater(tables["audit.AuditEvent"]["count"], 0)
                # Recompute balances using application selectors in a new process
                # connected to the restored database, not the source test connection.
                code = """
import django, json
from decimal import Decimal

django.setup()
from apps.tenants.models import Tenant
from apps.sales.models import Invoice
from apps.sales.selectors import financial_summary, invoice_financials
summary = financial_summary(Tenant.objects.get())
invoice = Invoice.objects.get(kind='invoice', lines__item__kind='service')
balance = invoice_financials(invoice)
assert summary['invoiced'] == Decimal('100.30')
assert summary['receipts'] == Decimal('68.00')
assert summary['receivables'] == Decimal('32.30')
assert balance['outstanding'] == Decimal('20.50')
assert balance['status'] == 'Partially paid'
from apps.purchasing.models import PurchaseOrder, PurchaseOrderSequence
order = PurchaseOrder.objects.get()
assert order.number == 'PO-000001' and order.status == 'issued'
assert order.total == Decimal('37.04')
assert order.lines.get().total == order.total
assert order.supplier_snapshot['name'] == 'Restore supplier'
assert PurchaseOrderSequence.objects.get().next_number == 2
from apps.inventory.models import (
    SalesDispatch, SalesDispatchLine, SalesDispatchReversal,
    StockAdjustment, StockBalance, StockMovement,
)
from apps.inventory.selectors import stock_discrepancies
main = StockBalance.objects.get(warehouse__code='MAIN', item__unit='box')
assert main.quantity == Decimal('2')
assert StockBalance.objects.get(warehouse__code='SHOP').quantity == Decimal('1')
shop = StockBalance.objects.get(warehouse__code='SHOP')
assert shop.inventory_value == Decimal('12.35')
assert main.inventory_value == Decimal('24.69')
assert StockMovement.objects.count() == 14
assert SalesDispatch.objects.count() == 2
assert SalesDispatchLine.objects.count() == 2
assert SalesDispatchReversal.objects.count() == 1
assert StockAdjustment.objects.count() == 3
opening = StockBalance.objects.get(item__name='Opening restore item')
assert opening.quantity == Decimal('2') and opening.revision == 6
assert opening.inventory_value == Decimal('4.50')
assert opening.average_unit_cost == Decimal('2.250000')
assert stock_discrepancies(Tenant.objects.get()) == []
from django.db import connection, transaction, DatabaseError
try:
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            'UPDATE inventory_stockmovement SET quantity=1 WHERE id=%s',
            [StockMovement.objects.first().pk],
        )
except DatabaseError:
    pass
else:
    raise AssertionError('Restored stock history must remain immutable')
try:
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute('DELETE FROM inventory_stockadjustment WHERE id=%s',
                       [StockAdjustment.objects.first().pk])
except DatabaseError:
    pass
else:
    raise AssertionError('Restored adjustments must remain immutable')
try:
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute('DELETE FROM inventory_salesdispatchline WHERE id=%s',
                       [SalesDispatchLine.objects.first().pk])
except DatabaseError:
    pass
else:
    raise AssertionError('Restored dispatch lines must remain immutable')
print(json.dumps({'financial_reconciliation': 'verified'}))
"""
                output = run(
                    [sys.executable, "-c", code],
                    {
                        **env,
                        "DATABASE_URL": target,
                        "DJANGO_SETTINGS_MODULE": "config.settings.restore",
                    },
                )
                self.assertEqual(
                    json.loads(output)["financial_reconciliation"], "verified"
                )
            finally:
                # This name was generated and created by this test only.
                admin.execute(
                    sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                        sql.Identifier(target_name)
                    )
                )


@skipUnless(
    os.environ.get("RUN_FINANCIAL_RESTORE") == "1"
    and bool(os.environ.get("RESTORE_AGE_BIN")),
    "Opt-in encrypted local restore drill",
)
class EncryptedFinancialRestoreTests(FinancialFixtures, TransactionTestCase):
    def test_encrypted_dump_restores_ledger_with_offline_recovery_key(self):
        import io
        import tempfile
        from pathlib import Path

        from scripts.encrypted_backup import backup, command
        from scripts.restore_encrypted_backup import restore_encrypted

        from apps.health.management.commands.restore_manifest import manifest
        from apps.health.test_encrypted_backup import storage_client

        params = connection.get_connection_params()
        self.assertIn(params.get("host"), {"localhost", "127.0.0.1", "::1"})
        self.assertTrue(params["dbname"].startswith("test_"))
        source = "postgresql://{}:{}@{}:{}/{}".format(
            quote(str(params.get("user", "")), safe=""),
            quote(str(params.get("password", "")), safe=""),
            "[::1]" if params["host"] == "::1" else params["host"],
            params.get("port") or 5432,
            quote(params["dbname"], safe=""),
        )
        target_name = "test_restore_" + uuid.uuid4().hex
        target = source.rsplit("/", 1)[0] + "/" + target_name
        invoice = self.issue()
        first = self.pay(invoice, "50.00")
        self.pay(invoice, "68.00")
        reverse_payment(
            tenant=self.tenant,
            actor=self.owner,
            payment_id=first.pk,
            reason="Synthetic encrypted restore",
            date=self.today,
            key=uuid.uuid4(),
        )
        self.issue(self.note(invoice))
        PilotOnboarding.objects.create(
            tenant=self.tenant, reviewed_at=timezone.now(), reviewed_by=self.owner
        )
        seed_billing_history(self.tenant, self.owner)
        expected = manifest()
        client = storage_client()
        age_bin = os.environ["RESTORE_AGE_BIN"]
        keygen = (
            str(Path(age_bin).with_name("age-keygen"))
            if "/" in age_bin
            else "age-keygen"
        )
        pg_bin = Path(os.environ.get("RESTORE_PG_BIN", ""))
        with tempfile.TemporaryDirectory() as folder:
            identity = Path(folder) / "identity.txt"
            command([keygen, "-o", str(identity)], dict(os.environ))
            public = run([keygen, "-y", str(identity)], dict(os.environ)).strip()
            captured = []

            def upload(**kwargs):
                content = kwargs["Body"].read()
                captured.append(content)
                client.head_object.return_value = {"ContentLength": len(content)}
                client.get_object.return_value = {"Body": io.BytesIO(content)}
                return {"VersionId": "synthetic-version"}

            client.put_object.side_effect = upload
            result = backup(
                {
                    **os.environ,
                    "BACKUP_DATABASE_URL": source,
                    "BACKUP_AGE_RECIPIENT": public,
                },
                client,
                pg_bin=str(pg_bin),
                age_bin=age_bin,
                allow_local=True,
            )
            self.assertEqual(result["status"], "uploaded_and_verified")
            self.assertTrue(captured[0].startswith(b"age-encryption.org/v1"))
            encrypted = Path(folder) / "backup.age"
            encrypted.write_bytes(captured[0])
            with psycopg.connect(source, autocommit=True) as admin:
                admin.execute(
                    sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target_name))
                )
                try:
                    restored = restore_encrypted(
                        {**os.environ, "RESTORE_DATABASE_URL": target},
                        encrypted,
                        identity,
                        result["sha256"],
                        pg_bin=str(pg_bin),
                        age_bin=age_bin,
                        expected_manifest=expected,
                    )
                    self.assertEqual(restored["status"], "restored_and_verified")
                    self.assertEqual(restored["manifest"], expected)
                    self.assertTrue(restored["source_manifest_compared"])
                    self.assertTrue(restored["plaintext_removed"])
                finally:
                    admin.execute(
                        sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                            sql.Identifier(target_name)
                        )
                    )
