from django import forms


class ReportPeriodForm(forms.Form):
    start = forms.DateField(
        required=False,
        label="From",
        widget=forms.DateInput(
            attrs={"type": "date", "class": "input input-bordered w-full"}
        ),
    )
    end = forms.DateField(
        required=False,
        label="Through",
        widget=forms.DateInput(
            attrs={"type": "date", "class": "input input-bordered w-full"}
        ),
    )

    def clean(self):
        values = super().clean()
        if (
            values.get("start")
            and values.get("end")
            and values["start"] > values["end"]
        ):
            raise forms.ValidationError(
                "The start date must be on or before the end date."
            )
        return values


class OperationsReportForm(ReportPeriodForm):
    warehouse = forms.ModelChoiceField(
        queryset=None,
        required=False,
        help_text=(
            "Filters current stock and movement postings. "
            "Purchase orders remain business-wide."
        ),
        widget=forms.Select(attrs={"class": "select select-bordered w-full"}),
    )

    def __init__(self, *args, tenant, **kwargs):
        from apps.inventory.models import Warehouse

        super().__init__(*args, **kwargs)
        self.fields["warehouse"].queryset = Warehouse.objects.filter(tenant=tenant)


class ProfitabilityReportForm(ReportPeriodForm):
    customer = forms.ModelChoiceField(
        queryset=None,
        required=False,
        widget=forms.Select(attrs={"class": "select select-bordered w-full"}),
    )
    item = forms.ModelChoiceField(
        queryset=None,
        required=False,
        label="Item",
        widget=forms.Select(attrs={"class": "select select-bordered w-full"}),
    )

    def __init__(self, *args, tenant, **kwargs):
        from apps.catalog.models import CatalogItem
        from apps.customers.models import Customer

        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = Customer.objects.filter(tenant=tenant)
        self.fields["item"].queryset = CatalogItem.objects.filter(tenant=tenant)
