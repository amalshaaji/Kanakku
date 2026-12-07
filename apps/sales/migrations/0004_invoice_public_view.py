from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sales", "0003_invoice_scope_confirmed")]

    operations = [
        migrations.AddField(
            model_name="invoice",
            name="public_token",
            field=models.UUIDField(blank=True, editable=False, null=True, unique=True),
        ),
        migrations.AddField(
            model_name="invoice",
            name="public_viewed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
