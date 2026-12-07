import re
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

from apps.catalog.models import CatalogItem
from apps.common.forms import AccessibleFormMixin
from apps.purchasing.models import Supplier
from apps.sales.forms import RequestKeyForm, StyledForm


class SupplierForm(AccessibleFormMixin, forms.ModelForm):
    class Meta:
        model = Supplier
        fields = [
            "name",
            "company_name",
            "email",
            "phone",
            "address",
            "country",
        ]
        widgets = {
            "name": forms.TextInput(
                attrs={"autocomplete": "name", "class": "input input-bordered w-full"}
            ),
            "company_name": forms.TextInput(
                attrs={
                    "autocomplete": "organization",
                    "class": "input input-bordered w-full",
                }
            ),
            "email": forms.EmailInput(
                attrs={"autocomplete": "email", "class": "input input-bordered w-full"}
            ),
            "phone": forms.TextInput(
                attrs={
                    "autocomplete": "tel",
                    "class": "input input-bordered w-full",
                }
            ),
            "address": forms.Textarea(
                attrs={
                    "autocomplete": "street-address",
                    "class": "textarea textarea-bordered w-full",
                    "rows": 3,
                }
            ),
            "country": forms.TextInput(
                attrs={
                    "autocomplete": "off",
                    "class": "input input-bordered w-full",
                }
            ),
        }
        help_texts = {
            "name": "A person or organization name.",
            "address": "Optional address text for future purchase documents.",
            "country": "Optional two-letter country code, such as IN or US.",
        }
        labels = {
            "name": "Supplier name",
            "company_name": "Organization",
            "address": "Address",
        }

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise ValidationError("Enter a supplier name.")
        return name

    def clean_company_name(self):
        return self.cleaned_data["company_name"].strip()

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        if phone:
            digits = re.sub(r"\D", "", phone)
            if (
                any(character not in "+0123456789().- " for character in phone)
                or phone.count("+") > 1
                or ("+" in phone and not phone.startswith("+"))
                or len(digits) < 5
            ):
                raise ValidationError(
                    "Enter a phone number using digits and common separators."
                )
        return phone

    def clean_address(self):
        return self.cleaned_data["address"].strip()

    def clean_country(self):
        country = self.cleaned_data["country"].strip().upper()
        if country and (len(country) != 2 or not country.isalpha()):
            raise ValidationError("Enter a two-letter country code.")
        return country


class PurchaseOrderForm(RequestKeyForm):
    revision = forms.IntegerField(widget=forms.HiddenInput, required=False)
    supplier = forms.ModelChoiceField(queryset=Supplier.objects.none())
    order_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    expected_on = forms.DateField(
        required=False,
        label="Expected delivery",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    reference = forms.CharField(
        max_length=100, required=False, label="Supplier quote reference"
    )
    delivery_address = forms.CharField(
        max_length=1000, required=False, widget=forms.Textarea
    )
    notes = forms.CharField(max_length=1000, required=False, widget=forms.Textarea)

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = Supplier.objects.filter(
            tenant=tenant, status="active"
        )

    def clean(self):
        data = super().clean()
        if (
            data.get("order_date")
            and data.get("expected_on")
            and data["expected_on"] < data["order_date"]
        ):
            self.add_error(
                "expected_on", "Expected delivery cannot precede the order date."
            )
        return data

    def payload(self):
        data = {
            field: self.cleaned_data[field]
            for field in [
                "order_date",
                "expected_on",
                "reference",
                "delivery_address",
                "notes",
            ]
        }
        data["supplier_id"] = self.cleaned_data["supplier"].pk
        return data


class PurchaseLineForm(StyledForm):
    item = forms.ModelChoiceField(
        queryset=CatalogItem.objects.none(), label="Catalog item"
    )
    quantity = forms.DecimalField(
        max_digits=10, decimal_places=4, min_value=Decimal("0.0001"), initial=1
    )
    unit_price = forms.DecimalField(
        max_digits=14,
        decimal_places=4,
        min_value=0,
        label="Purchase unit price (INR)",
        help_text=(
            "Enter the supplier's price before tax. "
            "Catalog selling prices are not used."
        ),
    )

    def __init__(self, *args, tenant, item_choices=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["item"].queryset = CatalogItem.objects.filter(
            tenant=tenant, active=True
        )
        if item_choices is not None:
            self.fields["item"].choices = [
                ("", self.fields["item"].empty_label), *item_choices
            ]

    def payload(self):
        return {
            "item_id": self.cleaned_data["item"].pk,
            "quantity": self.cleaned_data["quantity"],
            "unit_price": self.cleaned_data["unit_price"],
        }


PurchaseLineFormSet = forms.formset_factory(
    PurchaseLineForm,
    extra=1,
    can_delete=True,
    min_num=1,
    validate_min=True,
    max_num=100,
    validate_max=True,
    absolute_max=100,
)


class OrderActionForm(RequestKeyForm):
    revision = forms.IntegerField(widget=forms.HiddenInput, min_value=1)


class OrderCancelForm(OrderActionForm):
    reason = forms.CharField(
        max_length=1000, widget=forms.Textarea, label="Cancellation reason"
    )
