from decimal import Decimal

from django import forms

from apps.catalog.models import CatalogItem
from apps.inventory.models import Warehouse
from apps.sales.forms import RequestKeyForm, StyledForm


def products(tenant, active=True):
    query = CatalogItem.objects.filter(tenant=tenant, kind="product").exclude(unit="")
    return query.filter(active=True) if active else query


class WarehouseForm(RequestKeyForm):
    revision = forms.IntegerField(required=False, widget=forms.HiddenInput)
    code = forms.RegexField(
        regex=r"^[A-Za-z0-9_-]{1,32}$",
        max_length=32,
        help_text=(
            "Unique code, such as MAIN or SHOP-1. It cannot change after stock "
            "is posted."
        ),
    )
    name = forms.CharField(max_length=100)
    address = forms.CharField(max_length=1000, required=False, widget=forms.Textarea)
    active = forms.BooleanField(
        required=False,
        initial=True,
        help_text="Transfer all stock out before archiving a warehouse.",
    )

    def payload(self):
        return {
            field: self.cleaned_data[field]
            for field in ["code", "name", "address", "active"]
        }


class ReceiptForm(RequestKeyForm):
    warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.none())
    received_on = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}), label="Receipt date"
    )
    reference = forms.CharField(
        max_length=100,
        label="Delivery reference",
        help_text=(
            "Supplier delivery note or receipt reference. Each reference can "
            "be used once per order."
        ),
    )
    notes = forms.CharField(max_length=1000, required=False, widget=forms.Textarea)

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["warehouse"].queryset = Warehouse.objects.filter(
            tenant=tenant, active=True
        )


class ReceiptLineForm(StyledForm):
    order_line_id = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    quantity = forms.DecimalField(
        max_digits=10,
        decimal_places=4,
        min_value=Decimal("0"),
        required=False,
        label="Quantity to receive",
        help_text="Leave blank or enter zero to skip this line.",
    )


ReceiptLineFormSet = forms.formset_factory(
    ReceiptLineForm, extra=0, max_num=100, validate_max=True, absolute_max=100
)


class ReversalForm(RequestKeyForm):
    reason = forms.CharField(
        max_length=1000, widget=forms.Textarea, label="Reversal reason"
    )


class TransferForm(RequestKeyForm):
    source = forms.ModelChoiceField(
        queryset=Warehouse.objects.none(), label="From warehouse"
    )
    destination = forms.ModelChoiceField(
        queryset=Warehouse.objects.none(), label="To warehouse"
    )
    item = forms.ModelChoiceField(queryset=CatalogItem.objects.none(), label="Product")
    quantity = forms.DecimalField(
        max_digits=18, decimal_places=4, min_value=Decimal("0.0001")
    )
    notes = forms.CharField(
        max_length=1000, required=False, widget=forms.Textarea, label="Transfer notes"
    )

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        for field in ["source", "destination"]:
            self.fields[field].queryset = Warehouse.objects.filter(
                tenant=tenant, active=True
            )
        self.fields["item"].queryset = products(tenant, active=False)

    def clean(self):
        data = super().clean()
        if data.get("source") and data.get("source") == data.get("destination"):
            self.add_error("destination", "Choose two different warehouses.")
        return data


class ReorderForm(RequestKeyForm):
    warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.none())
    item = forms.ModelChoiceField(queryset=CatalogItem.objects.none(), label="Product")
    reorder_point = forms.DecimalField(
        max_digits=18,
        decimal_places=4,
        min_value=0,
        help_text=(
            "Show a low-stock alert at or below this quantity. Zero disables the alert."
        ),
    )

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["warehouse"].queryset = Warehouse.objects.filter(
            tenant=tenant, active=True
        )
        self.fields["item"].queryset = products(tenant)
