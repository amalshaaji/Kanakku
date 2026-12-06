from django.db import migrations


def approved_live_plans(apps, schema_editor):
    plans = apps.get_model("billing", "BillingPlan").objects.using(
        schema_editor.connection.alias
    )
    for code, name, amount, seats, owner_admin in (
        ("basic-299-inr-v1-live", "Basic", 29900, 3, True),
        ("pro-499-inr-v1-live", "Pro", 49900, 10, False),
    ):
        # Live catalogue versions never reuse a Test provider reference. Preserve
        # operator changes and existing subscriptions when the seed is repeated.
        plans.get_or_create(
            code=code,
            defaults={
                "name": name,
                "mode": "live",
                "amount_paise": amount,
                "billing_cycles": 12,
                "monthly_invoice_limit": None,
                "internal_user_limit": seats,
                "owner_admin_only": owner_admin,
                "visible": True,
                "published": False,
            },
        )


class Migration(migrations.Migration):
    dependencies = [("billing", "0010_billing_lifecycle")]
    operations = [migrations.RunPython(approved_live_plans, migrations.RunPython.noop)]
