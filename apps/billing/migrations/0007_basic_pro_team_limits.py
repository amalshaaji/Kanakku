from django.db import migrations


def configure_team_limits(apps, schema_editor):
    plans = apps.get_model("billing", "BillingPlan").objects.using(
        schema_editor.connection.alias
    )
    plans.filter(
        code="monthly-299-inr-v1-test", mode="test", amount_paise=29900
    ).update(internal_user_limit=3, owner_admin_only=True)
    plans.filter(code="pro-499-inr-v1-test", mode="test", amount_paise=49900).update(
        internal_user_limit=10, owner_admin_only=False
    )


class Migration(migrations.Migration):
    dependencies = [("billing", "0006_plan_team_entitlements")]
    operations = [
        migrations.RunPython(configure_team_limits, migrations.RunPython.noop)
    ]
