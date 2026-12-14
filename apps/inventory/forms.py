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
    batch_code = forms.CharField(
        max_length=80, required=False, label="Batch or lot code"
    )
    expires_on = forms.DateField(
        required=False,
        label="Expiry date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    order_line_id = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    quantity = forms.DecimalField(
        max_digits=10,
        decimal_places=4,
        min_value=Decimal("0"),
        required=False,
        label="Quantity to receive",
        help_text="Leave blank or enter zero to skip this line.",
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("expires_on") and not cleaned.get("batch_code"):
            self.add_error("batch_code", "Enter the batch code for this expiry date.")
        if not cleaned.get("quantity") and (
            cleaned.get("batch_code") or cleaned.get("expires_on")
        ):
            self.add_error("quantity", "Enter a quantity for this batch.")
        return cleaned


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


class AdjustmentForm(RequestKeyForm):
    warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.none())
    item = forms.ModelChoiceField(queryset=CatalogItem.objects.none(), label="Product")
    quantity = forms.DecimalField(
        max_digits=18,
        decimal_places=4,
        min_value=0,
        label="Counted quantity",
        help_text=(
            "Enter the total physically on hand in this warehouse, "
            "in the product's unit."
        ),
    )
    reason = forms.CharField(max_length=1000, widget=forms.Textarea)
    unit_cost = forms.DecimalField(
        max_digits=18,
        decimal_places=6,
        min_value=0,
        required=False,
        label="Average unit cost (INR)",
        help_text=(
            "Optional. Enter a cost to value the entire counted stock at this "
            "average, including opening stock, and to establish value for "
            "previously unvalued stock. Leave blank to retain the current average "
            "or keep opening stock unvalued."
        ),
    )

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["warehouse"].queryset = Warehouse.objects.filter(
            tenant=tenant, active=True
        )
        self.fields["item"].queryset = products(tenant)


class AdjustmentReviewForm(AdjustmentForm):
    expected_revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    expected_unit = forms.CharField(max_length=40, widget=forms.HiddenInput)
    expected_quantity = forms.DecimalField(
        max_digits=18, decimal_places=4, min_value=0, widget=forms.HiddenInput
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget = forms.HiddenInput()


class DispatchForm(RequestKeyForm):
    warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.none())
    dispatched_on = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}), label="Dispatch date"
    )
    reference = forms.CharField(
        max_length=100,
        label="Dispatch reference",
        help_text=(
            "A shipment reference used once per invoice, including reversed dispatches."
        ),
    )
    notes = forms.CharField(max_length=1000, required=False, widget=forms.Textarea)
    goods_dispatched = forms.BooleanField(
        label="The quantities entered have physically left this warehouse."
    )

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["warehouse"].queryset = Warehouse.objects.filter(
            tenant=tenant, active=True
        )


class DispatchLineForm(StyledForm):
    invoice_line_id = forms.UUIDField(widget=forms.HiddenInput)
    quantity = forms.DecimalField(
        max_digits=14,
        decimal_places=4,
        min_value=Decimal("0"),
        required=False,
        label="Quantity to dispatch",
        help_text="Leave blank or enter zero to skip this line.",
    )


DispatchLineFormSet = forms.formset_factory(
    DispatchLineForm, extra=0, max_num=100, validate_max=True, absolute_max=100
)


class DispatchReversalForm(ReversalForm):
    goods_returned = forms.BooleanField(
        label="The indicated goods are back in the original warehouse."
    )
