from django import forms

from apps.reports.models import OperatingExpense


class OperatingExpenseForm(forms.ModelForm):
    class Meta:
        model = OperatingExpense
        fields = ("date", "category", "description", "amount", "reference")
        widgets = {
            "date": forms.DateInput(
                attrs={"type": "date", "class": "input input-bordered w-full"}
            ),
            "category": forms.Select(attrs={"class": "select select-bordered w-full"}),
            "description": forms.TextInput(
                attrs={"class": "input input-bordered w-full", "maxlength": 200}
            ),
            "amount": forms.NumberInput(
                attrs={
                    "class": "input input-bordered w-full",
                    "min": "0.01",
                    "step": "0.01",
                }
            ),
            "reference": forms.TextInput(
                attrs={"class": "input input-bordered w-full", "maxlength": 100}
            ),
        }

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if not amount.is_finite() or amount <= 0:
            raise forms.ValidationError("Enter an expense amount greater than zero.")
        return amount
