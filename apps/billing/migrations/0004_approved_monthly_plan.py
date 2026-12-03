from django.db import migrations


def approved_monthly_plan(apps, schema_editor):
    Plan = apps.get_model("billing", "BillingPlan")
    Plan.objects.using(schema_editor.connection.alias).get_or_create(
        code="monthly-299-inr-v1-test",
        defaults={
            "name": "Monthly",
            "mode": "test",
            "amount_paise": 29900,
            "billing_cycles": 12,
            "monthly_invoice_limit": None,
            "razorpay_plan_id": None,
            "visible": True,
            "published": False,
        },
    )


class Migration(migrations.Migration):
    dependencies = [("billing", "0003_monthly_plan_provisioning")]
    operations = [
        migrations.RunPython(approved_monthly_plan, migrations.RunPython.noop)
    ]
