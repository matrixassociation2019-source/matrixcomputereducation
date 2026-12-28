from django import forms
from django.core.exceptions import ValidationError

from centers.models import Center
from enquiries.models import normalize_mobile

from .models import PublicCourse


class QuickSyllabusUnlockForm(forms.Form):
    """Fast 2-field form (Name + Mobile) to unlock a course's full Syllabus PDF."""
    name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            "class": "pub-input",
            "placeholder": "Your full name",
            "autocomplete": "name",
        }),
    )
    mobile_no = forms.CharField(
        max_length=15,
        widget=forms.TextInput(attrs={
            "class": "pub-input",
            "placeholder": "10-digit WhatsApp / Mobile number",
            "inputmode": "numeric",
            "autocomplete": "tel",
        }),
    )
    course_id = forms.IntegerField(widget=forms.HiddenInput())
    website_url = forms.CharField(required=False, widget=forms.HiddenInput())

    def clean_name(self):
        name = (self.cleaned_data.get("name") or "").strip()
        if len(name) < 2:
            raise ValidationError("Please enter your name.")
        return name

    def clean_mobile_no(self):
        return normalize_mobile(self.cleaned_data.get("mobile_no", ""))


class PublicEnquiryForm(forms.Form):
    """General public tech-course enquiry form on the homepage."""
    name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            "class": "pub-input",
            "placeholder": "Student or Parent Name *",
            "autocomplete": "name",
        }),
    )
    mobile_no = forms.CharField(
        max_length=15,
        widget=forms.TextInput(attrs={
            "class": "pub-input",
            "placeholder": "10-digit Mobile / WhatsApp Number *",
            "inputmode": "numeric",
            "autocomplete": "tel",
        }),
    )
    course = forms.ModelChoiceField(
        queryset=PublicCourse.objects.none(),
        required=False,
        empty_label="Select Interested Course (Optional)",
        widget=forms.Select(attrs={"class": "pub-input"}),
    )
    preferred_center = forms.ModelChoiceField(
        queryset=Center.objects.none(),
        required=False,
        empty_label="Preferred Center (Optional)",
        widget=forms.Select(attrs={"class": "pub-input"}),
    )
    notes = forms.CharField(
        required=False,
        max_length=500,
        widget=forms.Textarea(attrs={
            "class": "pub-input pub-textarea",
            "rows": 3,
            "placeholder": "Preferred timing or any question (optional)...",
        }),
    )
    website_url = forms.CharField(required=False, widget=forms.HiddenInput())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["course"].queryset = PublicCourse.objects.filter(
            is_published=True
        ).order_by("display_order", "title")
        self.fields["preferred_center"].queryset = Center.objects.filter(
            is_active=True
        ).order_by("name")

    def clean_name(self):
        name = (self.cleaned_data.get("name") or "").strip()
        if len(name) < 2:
            raise ValidationError("Please enter a valid name.")
        return name

    def clean_mobile_no(self):
        return normalize_mobile(self.cleaned_data.get("mobile_no", ""))