from django import forms
import re
from accounts.models import RoleChoices
from .models import RecipientType, WhatsAppTemplate


def _get_role_choices():
    if hasattr(RoleChoices, "choices"):
        return list(RoleChoices.choices)
    return [
        (val, val.replace("_", " ").title())
        for attr, val in vars(RoleChoices).items()
        if attr.isupper() and isinstance(val, str)
    ]


class WhatsAppTemplateForm(forms.ModelForm):
    allowed_sender_roles = forms.MultipleChoiceField(
        choices=[],
        required=False,
        widget=forms.CheckboxSelectMultiple(),
        help_text="Select which staff roles can send this template (Managers always have access).",
    )
    allowed_recipient_types = forms.MultipleChoiceField(
        choices=RecipientType.choices,
        required=False,
        widget=forms.CheckboxSelectMultiple(),
        help_text="Select which recipient types can receive this template.",
    )
    variables_csv = forms.CharField(
        required=False,
        label="Available Placeholder Chips (comma-separated)",
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "student_name, amount, due_date, institute_name"}
        ),
    )

    class Meta:
        model = WhatsAppTemplate
        fields = [
            "event_code",
            "title",
            "category",
            "default_recipient_type",
            "body",
            "meta_template_name",
            "is_active",
        ]
        widgets = {
            "event_code": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., FEE_OVERDUE"}),
            "title": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Overdue Fee Reminder"}),
            "category": forms.Select(attrs={"class": "form-control"}),
            "default_recipient_type": forms.Select(attrs={"class": "form-control"}),
            "body": forms.Textarea(attrs={"class": "form-control", "rows": 7, "id": "id_template_body"}),
            "meta_template_name": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "Optional — for Meta Cloud API mode"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["allowed_sender_roles"].choices = _get_role_choices()
        if self.instance and self.instance.pk:
            # Lock event_code on edit so MIS buttons stay wired
            self.fields["event_code"].disabled = True
            self.fields["allowed_sender_roles"].initial = self.instance.allowed_sender_roles or []
            self.fields["allowed_recipient_types"].initial = self.instance.allowed_recipient_types or []
            self.fields["variables_csv"].initial = ", ".join(self.instance.available_variables or [])
        else:
            self.fields["allowed_sender_roles"].initial = [RoleChoices.MANAGER]
            self.fields["allowed_recipient_types"].initial = [RecipientType.STUDENT, RecipientType.GUARDIAN]

    def clean_event_code(self):
        code = (self.cleaned_data.get("event_code") or "").strip().upper().replace(" ", "_")
        return code

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.allowed_sender_roles = list(self.cleaned_data.get("allowed_sender_roles") or [])
        obj.allowed_recipient_types = list(self.cleaned_data.get("allowed_recipient_types") or [])
        raw_vars = (self.cleaned_data.get("variables_csv") or "").strip()
        if raw_vars:
            obj.available_variables = [v.strip().strip("{}") for v in raw_vars.split(",") if v.strip()]
        else:
            obj.available_variables = list(dict.fromkeys(re.findall(r"\{([a-zA-Z0-9_]+)\}", obj.body or "")))
        if commit:
            obj.save()
        return obj