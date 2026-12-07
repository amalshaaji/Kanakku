import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("tenants", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="LiveEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(max_length=64)),
                ("object_type", models.CharField(blank=True, max_length=32)),
                ("object_id", models.CharField(blank=True, max_length=64)),
                ("payload", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="live_events", to=settings.AUTH_USER_MODEL)),
                ("recipient", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="tenants.tenant")),
            ],
            options={"ordering": ["id"]},
        ),
        migrations.AddIndex(
            model_name="liveevent",
            index=models.Index(fields=["tenant", "id"], name="live_event_tenant_id_idx"),
        ),
        migrations.AddIndex(
            model_name="liveevent",
            index=models.Index(fields=["recipient", "id"], name="live_event_recipient_id_idx"),
        ),
        migrations.CreateModel(
            name="RecordPresence",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("object_type", models.CharField(max_length=24)),
                ("object_id", models.CharField(max_length=64)),
                ("viewing", models.BooleanField(default=True)),
                ("editing", models.BooleanField(default=False)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="tenants.tenant")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.AddConstraint(
            model_name="recordpresence",
            constraint=models.UniqueConstraint(fields=("tenant", "user", "object_type", "object_id"), name="live_presence_user_record_uniq"),
        ),
        migrations.AddIndex(
            model_name="recordpresence",
            index=models.Index(fields=["tenant", "object_type", "object_id", "updated_at"], name="live_presence_record_idx"),
        ),
    ]
