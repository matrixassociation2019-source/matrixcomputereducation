from django import forms
from centers.models import BatchCategory
from .models import Course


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
            "duration_months": forms.NumberInput(attrs={"class": "form-control", "min": 1}),
            "course_fee": forms.NumberInput(attrs={"class": "form-control", "min": 0, "step": "0.01"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3, "placeholder": "Key modules or syllabus highlights..."}),
            "duration_days": forms.NumberInput(
                attrs={"class": "form-control", "min": "1", "placeholder": "e.g., 45 or 60"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = BatchCategory.objects.filter(is_active=True)