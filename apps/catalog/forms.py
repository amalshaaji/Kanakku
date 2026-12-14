from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

from apps.catalog.barcodes import sku_barcode
from apps.catalog.models import CatalogItem
from apps.common.forms import AccessibleFormMixin
from apps.inventory.models import Warehouse


class CatalogItemForm(AccessibleFormMixin, forms.ModelForm):
    price = forms.DecimalField(
        label="Unit price",
        help_text="Per unit, with up to four decimal places.",
        max_digits=14,
        decimal_places=4,
        min_value=Decimal("0"),
        widget=forms.NumberInput(
            attrs={"class": "input input-bordered w-full", "step": "0.0001"}
        ),
    )
    tax_rate = forms.DecimalField(
        label="GST rate (%)",
        help_text="Enter the applicable percentage selected for this item.",
        max_digits=7,
        decimal_places=4,
        min_value=Decimal("0"),
        required=False,
        widget=forms.NumberInput(
            attrs={"class": "input input-bordered w-full", "step": "0.0001"}
        ),
    )

    class Meta:
        model = CatalogItem
        fields = [
            "name",
            "kind",
            "sku",
            "description",
            "unit",
            "price",
            "hsn_sac",
            "tax_treatment",
            "tax_rate",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "input input-bordered w-full"}),
            "kind": forms.Select(attrs={"class": "select select-bordered w-full"}),
            "sku": forms.TextInput(
                attrs={"autocomplete": "off", "class": "input input-bordered w-full"}
            ),
            "description": forms.Textarea(
                attrs={
                    "class": "textarea textarea-bordered w-full",
                    "rows": 4,
                }
            ),
            "unit": forms.TextInput(attrs={"class": "input input-bordered w-full"}),
            "hsn_sac": forms.TextInput(
                attrs={"inputmode": "numeric", "class": "input input-bordered w-full"}
            ),
            "tax_treatment": forms.Select(
                attrs={"class": "select select-bordered w-full"}
            ),
        }
        help_texts = {
            "sku": "Optional. SKU values must be unique within this business.",
            "unit": "Use pcs, box, or another unit. Required for stock entry.",
            "hsn_sac": "Enter the HSN or SAC code selected for this item.",
            "tax_treatment": "Confirm the tax treatment for this item.",
        }
        labels = {"hsn_sac": "HSN/SAC code", "unit": "Unit of measure"}

    def __init__(self, *args, tenant, **kwargs):
        self.tenant = tenant
        super().__init__(*args, **kwargs)
        self.fields["price"].label = f"Unit price ({tenant.currency})"
        self.fields["hsn_sac"].required = True
        self.fields["tax_treatment"].required = True

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise ValidationError("Enter a product or service name.")
        return name

    def clean_sku(self):
        sku = (self.cleaned_data["sku"] or "").strip()
        if not sku:
            return None
        duplicates = CatalogItem.objects.filter(tenant=self.tenant, sku__iexact=sku)
        if self.instance.pk:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise ValidationError("This SKU is already used in this business.")
        return sku

    def clean_description(self):
        return (self.cleaned_data["description"] or "").strip()

    def clean_unit(self):
        return (self.cleaned_data["unit"] or "").strip()

    def clean_hsn_sac(self):
        code = (self.cleaned_data["hsn_sac"] or "").strip()
        if not code or not code.isascii() or not code.isdigit():
            raise ValidationError("Enter the numeric HSN or SAC code for this item.")
        return code

    def clean(self):
        cleaned = super().clean()
        treatment = cleaned.get("tax_treatment")
        rate = cleaned.get("tax_rate")
        if treatment == CatalogItem.TaxTreatment.TAXABLE:
            if rate is None:
                self.add_error("tax_rate", "Enter the applicable GST rate.")
            elif rate <= 0:
                self.add_error("tax_rate", "Taxable items need a positive GST rate.")
        elif treatment == CatalogItem.TaxTreatment.EXEMPT:
            if rate not in (None, Decimal("0")):
                self.add_error("tax_rate", "Exempt items must have a zero GST rate.")
            else:
                cleaned["tax_rate"] = Decimal("0")
        return cleaned


class CatalogItemCreateForm(CatalogItemForm):
    opening_quantity = forms.DecimalField(
        label="Quantity",
        help_text="Optional. Enter the stock already on hand for a new product.",
        max_digits=18,
        decimal_places=4,
        min_value=Decimal("0"),
        required=False,
        widget=forms.NumberInput(
            attrs={"class": "input input-bordered w-full", "step": "0.0001"}
        ),
    )
    warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.none(),
        help_text="Skip this if only one warehouse is available.",
        required=False,
        widget=forms.Select(attrs={"class": "select select-bordered w-full"}),
    )

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, tenant=tenant, **kwargs)
        self.fields["warehouse"].queryset = Warehouse.objects.filter(
            tenant=tenant, active=True
        )
        self.order_fields(
            [
                "name",
                "kind",
                "sku",
                "description",
                "opening_quantity",
                "unit",
                "price",
                "warehouse",
            ]
        )

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("opening_quantity"):
            return cleaned
        if cleaned.get("kind") != CatalogItem.Kind.PRODUCT:
            self.add_error("opening_quantity", "Opening stock applies to products.")
        if not cleaned.get("unit"):
            self.add_error("unit", "Enter a unit for opening stock.")
        if not cleaned.get("warehouse") and "warehouse" not in self.errors:
            choices = list(self.fields["warehouse"].queryset[:2])
            if len(choices) == 1:
                cleaned["warehouse"] = choices[0]
            else:
                self.add_error(
                    "warehouse",
                    "Choose an active warehouse."
                    if choices
                    else "Add an active warehouse before recording opening stock.",
                )
        return cleaned


class CatalogVariantForm(CatalogItemCreateForm):
    size = forms.CharField(max_length=30, required=False)
    colour = forms.CharField(max_length=40, required=False)

    def __init__(self, *args, parent, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sku"].required = True
        self.fields["kind"].disabled = True
        self.fields["kind"].widget = forms.HiddenInput()
        self.fields["kind"].initial = CatalogItem.Kind.PRODUCT
        for field in (
            "name",
            "description",
            "unit",
            "price",
            "hsn_sac",
            "tax_treatment",
            "tax_rate",
        ):
            self.fields[field].initial = getattr(parent, field)
        for field in ("size", "colour"):
            self.fields[field].widget.attrs["class"] = "input input-bordered w-full"
        self.order_fields(
            [
                "name",
                "size",
                "colour",
                "sku",
                "description",
                "opening_quantity",
                "unit",
                "price",
                "warehouse",
            ]
        )

    def clean_sku(self):
        sku = super().clean_sku()
        if not sku_barcode(sku):
            raise ValidationError(
                "Use printable ASCII letters, numbers or symbols for the SKU."
            )
        return sku

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("size") and not cleaned.get("colour"):
            self.add_error("size", "Enter a size, a colour, or both.")
        return cleaned
