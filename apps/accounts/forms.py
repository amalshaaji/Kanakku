from django import forms
from django.core.exceptions import ValidationError


class KanakkuSignupForm(forms.Form):
    full_name = forms.CharField(max_length=160, label="Full name")
    business_name = forms.CharField(max_length=200, label="Business or department")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("email", "password1", "password2"):
            if name in self.fields:
                self.fields[name].widget.attrs.update(
                    {"class": "input input-bordered w-full"}
                )
        self.fields["full_name"].widget.attrs.update(
            {"autocomplete": "name", "class": "input input-bordered w-full"}
        )
        self.fields["business_name"].widget.attrs.update(
            {"autocomplete": "organization", "class": "input input-bordered w-full"}
        )

    def clean_full_name(self):
        value = " ".join(self.cleaned_data["full_name"].split())
        if not value:
            raise ValidationError("Enter your name.")
        return value

    def clean_business_name(self):
        value = " ".join(self.cleaned_data["business_name"].split())
        if not value:
            raise ValidationError("Enter your business or department name.")
        return value

    def signup(self, request, user):
        from apps.tenants.services import create_tenant_for_owner

        user.full_name = self.cleaned_data["full_name"]
        user.save(update_fields=["full_name"])
        create_tenant_for_owner(
            owner=user,
            form_data={
                "name": self.cleaned_data["business_name"],
                "country": "IN",
                "currency": "INR",
                "timezone": "Asia/Kolkata",
            },
            correlation_id=getattr(request, "request_id", ""),
        )
