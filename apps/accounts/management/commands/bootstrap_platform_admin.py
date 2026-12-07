import os

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction


class Command(BaseCommand):
    help = "Create a platform superuser from one-time deployment environment values."

    def handle(self, *args, **options):
        email = os.environ.get(
            "SEED_ADMIN_EMAIL", os.environ.get("KANAKKU_BOOTSTRAP_ADMIN_EMAIL", "")
        ).strip().lower()
        password = os.environ.get(
            "SEED_ADMIN_PASSWORD",
            os.environ.get("KANAKKU_BOOTSTRAP_ADMIN_PASSWORD", ""),
        )
        name = os.environ.get("SEED_ADMIN_NAME", "").strip()
        if not email or not password:
            raise CommandError("Both platform admin bootstrap variables are required.")
        try:
            validate_email(email)
        except ValidationError as error:
            raise CommandError("The platform admin email is invalid.") from error

        user_model = get_user_model()
        email = user_model.objects.normalize_email(email)
        with transaction.atomic():
            user = (
                user_model.objects.select_for_update()
                .filter(email__iexact=email)
                .first()
            )
            if user:
                if not user.is_active:
                    raise CommandError(
                        "The configured platform admin account is inactive."
                    )
                if not (user.is_staff and user.is_superuser):
                    if not user.check_password(password):
                        raise CommandError(
                            "An account with this email exists; "
                            "its password did not match."
                        )
                    user.is_staff = True
                    user.is_superuser = True
                    user.save(update_fields=["is_staff", "is_superuser"])
                    result = "Existing account promoted to platform admin."
                else:
                    result = "Platform admin reused; existing password unchanged."
                if name and not user.full_name:
                    user.full_name = name[:160]
                    user.save(update_fields=["full_name"])
            else:
                candidate = user_model(email=email)
                try:
                    validate_password(password, user=candidate)
                except ValidationError as error:
                    raise CommandError(
                        "The platform admin password does not meet policy."
                    ) from error
                user = user_model.objects.create_superuser(
                    email=email, password=password, full_name=name[:160]
                )
                result = "Platform admin created."

            email_address, _ = EmailAddress.objects.get_or_create(
                user=user,
                email=user.email,
                defaults={"primary": True, "verified": True},
            )
            if not email_address.verified:
                email_address.verified = True
                email_address.save(update_fields=["verified"])
            email_address.set_as_primary()
        self.stdout.write(result + " MFA setup is required at first sign-in.")
