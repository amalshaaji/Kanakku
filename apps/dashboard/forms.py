from allauth.account.adapter import get_adapter
from allauth.account.forms import LoginForm
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError


class AdminStaffSignupForm(forms.Form):
    email = forms.EmailField(label="Staff email")
    password1 = forms.CharField(
        label="Temporary password", widget=forms.PasswordInput, strip=False
    )
    password2 = forms.CharField(
        label="Confirm password", widget=forms.PasswordInput, strip=False
    )

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if get_user_model().objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password1")
        confirmation = cleaned.get("password2")
        if password and confirmation and password != confirmation:
            self.add_error("password2", "The passwords do not match.")
        if password:
            candidate = get_user_model()(email=cleaned.get("email", ""))
            validate_password(password, user=candidate)
        return cleaned

    def save(self, *, request, actor):
        from allauth.account.models import EmailAddress
        from django.db import transaction

        from apps.audit.services import record_event

        with transaction.atomic():
            user = get_user_model().objects.create_user(
                email=self.cleaned_data["email"],
                password=self.cleaned_data["password1"],
                is_staff=True,
            )
            email = EmailAddress.objects.add_email(
                request, user, user.email, confirm=True
            )
            email.primary = True
            email.save(update_fields=["primary"])
            record_event(
                tenant=None,
                actor=actor,
                action="platform_admin.staff_account_created",
                entity_type="platform_admin",
                entity_id=user.pk,
                correlation_id=getattr(request, "request_id", ""),
                metadata={"email": user.email},
            )
        return user


class AdminPortalLoginForm(LoginForm):
    """Authenticate platform staff through the dedicated admin sign-in page."""

    def clean(self):
        cleaned = super().clean()
        if not self.errors and self.user and not self.user.is_staff:
            self.user = None
            raise get_adapter(self.request).validation_error("invalid_login")
        return cleaned
