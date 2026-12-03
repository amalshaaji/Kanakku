from django.db import migrations


def basic_and_pro(apps, schema_editor):
    Plan = apps.get_model("billing", "BillingPlan")
    plans = Plan.objects.using(schema_editor.connection.alias)
    basic, _ = plans.get_or_create(
        code="monthly-299-inr-v1-test",
        defaults={
            "name": "Basic",
            "mode": "test",
            "amount_paise": 29900,
            "billing_cycles": 12,
            "monthly_invoice_limit": None,
            "visible": True,
            "published": False,
        },
    )
    # Keep the existing plan ID, provider binding and subscription history.
    # Only its display name changes; financial terms remain untouched.
    if basic.mode == "test" and basic.amount_paise == 29900:
        plans.filter(pk=basic.pk).update(name="Basic")
    plans.get_or_create(
        code="pro-499-inr-v1-test",
        defaults={
            "name": "Pro",
            "mode": "test",
            "amount_paise": 49900,
            "billing_cycles": 12,
            "monthly_invoice_limit": None,
            "visible": True,
            "published": False,
        },
    )


class Migration(migrations.Migration):
    dependencies = [("billing", "0004_approved_monthly_plan")]
    operations = [migrations.RunPython(basic_and_pro, migrations.RunPython.noop)]
