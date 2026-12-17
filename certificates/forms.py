from django import forms
from .models import Certificate


class CertificateUpdateForm(forms.ModelForm):
    class Meta:
        model = Certificate
        fields = ["status", "created_in_graphic_date", "printed_date", "given_date", "collected_by_note", "remarks"]
        widgets = {
            "status": forms.Select(attrs={"class": "form-control"}),
            "created_in_graphic_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "printed_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "given_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "collected_by_note": forms.TextInput(attrs={"class": "form-control", "placeholder": "Collected by Self / Parent..."}),
            "remarks": forms.TextInput(attrs={"class": "form-control"}),
        }