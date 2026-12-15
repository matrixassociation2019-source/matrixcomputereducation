from django import forms
from accounts.models import User
from .models import StudentHoliday,StaffShift, StaffTimeLog


class StudentHolidayForm(forms.ModelForm):
    class Meta:
        model = StudentHoliday
        fields = ["student", "start_date", "end_date", "reason"]
        widgets = {
            "student": forms.Select(attrs={"class": "form-control"}),
            "start_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "end_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "reason": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Village trip / College exams"}),
        }


class StaffShiftForm(forms.ModelForm):
    class Meta:
        model = StaffShift
        fields = ["staff", "center", "shift_label", "start_time", "end_time", "is_active"]
        widgets = {
            "staff": forms.Select(attrs={"class": "form-control"}),
            "center": forms.Select(attrs={"class": "form-control"}),
            "shift_label": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Morning 8-12"}),
            "start_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
            "end_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["staff"].queryset = User.objects.filter(is_active=True).order_by("first_name", "username")


class ManagerStaffTimeLogForm(forms.ModelForm):
    """Allows Managers to manually log or correct any staff member's In/Out punch or Leave."""
    class Meta:
        model = StaffTimeLog
        fields = ["staff", "date", "center", "in_time", "out_time", "status", "remarks"]
        widgets = {
            "staff": forms.Select(attrs={"class": "form-control"}),
            "date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "center": forms.Select(attrs={"class": "form-control"}),
            "in_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
            "out_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "remarks": forms.TextInput(attrs={"class": "form-control", "placeholder": "Optional note..."}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["staff"].queryset = User.objects.filter(is_active=True).order_by("first_name", "username")