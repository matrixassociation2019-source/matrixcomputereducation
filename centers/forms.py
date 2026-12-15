from django import forms
from accounts.models import RoleChoices, User
from .models import Batch, BatchCategory, Center, CenterCapacity


class BatchCategoryForm(forms.ModelForm):
    class Meta:
        model = BatchCategory
        fields = ["name", "resource_label", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Computer, English, Commerce"}),
            "resource_label": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., PCs or Seats"}),
        }


class CenterForm(forms.ModelForm):
    class Meta:
        model = Center
        fields = ["name", "address", "contact_no", "open_time", "close_time", "present_counsellors", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "address": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "contact_no": forms.TextInput(attrs={"class": "form-control"}),
            "open_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
            "close_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
            "present_counsellors": forms.SelectMultiple(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["present_counsellors"].queryset = User.objects.filter(
            groups__name=RoleChoices.COUNSELLOR,
            is_active=True,
        ).distinct()


class CenterCapacityForm(forms.ModelForm):
    class Meta:
        model = CenterCapacity
        fields = ["center", "category", "total_units", "repair_units"]
        widgets = {
            "center": forms.Select(attrs={"class": "form-control"}),
            "category": forms.Select(attrs={"class": "form-control"}),
            "total_units": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
            "repair_units": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
        }


class BatchForm(forms.ModelForm):
    class Meta:
        model = Batch
        fields = ["name", "center", "category", "start_time", "end_time", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Morning Slot 1"}),
            "center": forms.Select(attrs={"class": "form-control"}),
            "category": forms.Select(attrs={"class": "form-control"}),
            "start_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
            "end_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["center"].empty_label = "Global (All Centers)"
        self.fields["category"].empty_label = "All Categories"