from django import forms
from centers.models import BatchCategory
from .models import Course

WORKING_DAYS_PER_MONTH = 26  # ~30 calendar days minus 4 Sundays


class CourseForm(forms.ModelForm):
    class Meta:
        model = Course
        fields = [
            "category",
            "code",
            "name",
            "duration_days",
            "duration_months",
            "course_fee",
            "description",
            "has_exam",
            "is_active",
        ]
        widgets = {
            "category": forms.Select(attrs={"class": "form-control"}),
            "code": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., PY-01, ENG-01"}),
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Python & Django Full Stack"}),
            "duration_days": forms.NumberInput(
                attrs={"class": "form-control", "min": 1, "placeholder": "e.g., 45 or 60", "id": "id_duration_days"}
            ),
            "duration_months": forms.NumberInput(
                attrs={"class": "form-control", "min": 1, "id": "id_duration_months"}
            ),
            "course_fee": forms.NumberInput(attrs={"class": "form-control", "min": 0, "step": "0.01"}),
            "description": forms.Textarea(
                attrs={"class": "form-control", "rows": 3, "placeholder": "Key modules or syllabus highlights..."}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = BatchCategory.objects.filter(is_active=True)
        self.fields["duration_months"].required = False

    def clean_code(self):
        code = (self.cleaned_data.get("code") or "").strip().upper()
        qs = Course.objects.filter(code=code)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(f"A course with code '{code}' already exists.")
        return code

    def clean(self):
        cleaned = super().clean()
        days = cleaned.get("duration_days")
        months = cleaned.get("duration_months")

        if days and not months:
            cleaned["duration_months"] = max(1, round(days / WORKING_DAYS_PER_MONTH))
        elif not months:
            cleaned["duration_months"] = 1

        return cleaned