import json
import re
from string import Formatter

from django import forms

from accounts.models import RoleChoices
from .defaults import DEFAULT_TEMPLATES_MAP
from .models import RecipientType, WhatsAppTemplate


def _get_role_choices():
    if hasattr(RoleChoices, "choices"):
        return list(RoleChoices.choices)
    return [
        (val, val.replace("_", " ").title())
        for attr, val in vars(RoleChoices).items()
        if attr.isupper() and isinstance(val, str)
    ]


def _extract_placeholders_from_body(body: str) -> list[str]:
    found = []
    try:
        for _, field_name, _, _ in Formatter().parse(body or ""):
            if field_name and field_name not in found:
                found.append(field_name)
    except ValueError:
        return []
    return found


class WhatsAppTemplateForm(forms.ModelForm):
    allowed_sender_roles = forms.MultipleChoiceField(
        choices=[],
        required=False,
        widget=forms.CheckboxSelectMultiple(),
        help_text="Managers always have access. Leave empty to allow all staff roles.",
    )
    allowed_recipient_types = forms.MultipleChoiceField(
        choices=RecipientType.choices,
        required=False,
        widget=forms.CheckboxSelectMultiple(),
        help_text="Select which recipient categories staff can pick in the WhatsApp modal.",
    )
    meta_body_params = forms.CharField(
        required=False,
        label="Meta Body Parameters ({{1}}, {{2}}...)",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., student_name, amount, due_date (leave blank to auto-detect from body)",
            }
        ),
        help_text="Comma-separated variable names matching Meta {{1}}, {{2}} order. Leave blank to auto-detect from the message body.",
    )

    class Meta:
        model = WhatsAppTemplate
        fields = [
            "title",
            "event_code",
            "category",
            "default_recipient_type",
            "allowed_sender_roles",
            "allowed_recipient_types",
            "body",
            "meta_template_name",
            "meta_language_code",
            "meta_body_params",
            "is_active",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Overdue Fee Reminder"}),
            "event_code": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., FEE_OVERDUE"}),
            "category": forms.Select(attrs={"class": "form-control"}),
            "default_recipient_type": forms.Select(attrs={"class": "form-control"}),
            "body": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 7,
                    "placeholder": "Hello {student_name},\n\nWrite your template text here...",
                }
            ),
            "meta_template_name": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "e.g., fee_overdue_reminder (lowercase & underscores only)",
                }
            ),
            "meta_language_code": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "list": "meta-lang-options",
                    "placeholder": "en",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["allowed_sender_roles"].choices = _get_role_choices()

        if self.instance and self.instance.pk:
            self.initial["allowed_sender_roles"] = list(self.instance.allowed_sender_roles or [])
            self.initial["allowed_recipient_types"] = list(self.instance.allowed_recipient_types or [])
            raw_params = self.instance.meta_body_params or []
            self.initial["meta_body_params"] = ", ".join(str(p) for p in raw_params) if isinstance(raw_params, list) else ""
            if not self.instance.meta_language_code:
                self.initial["meta_language_code"] = "en"

            # Prevent breaking built-in MIS triggers by locking factory event_code
            if self.instance.event_code in DEFAULT_TEMPLATES_MAP:
                self.fields["event_code"].disabled = True
                self.fields["event_code"].help_text = "Built-in MIS trigger key (locked)."
        else:
            self.initial.setdefault("meta_language_code", "en")

    def clean_event_code(self):
        code = (self.cleaned_data.get("event_code") or "").strip().upper().replace(" ", "_")
        if not re.fullmatch(r"[A-Z0-9_]+", code):
            raise forms.ValidationError("Use only uppercase letters, numbers, and underscores (e.g., FEE_OVERDUE).")
        return code

    def clean_meta_template_name(self):
        name = (self.cleaned_data.get("meta_template_name") or "").strip().lower()
        if name and not re.fullmatch(r"[a-z0-9_]+", name):
            raise forms.ValidationError(
                "Meta template names may only contain lowercase letters, numbers, and underscores (e.g., fee_overdue_reminder)."
            )
        return name

    def clean_meta_language_code(self):
        lang = (self.cleaned_data.get("meta_language_code") or "").strip()
        return lang or "en"

    def clean_meta_body_params(self):
        raw = (self.cleaned_data.get("meta_body_params") or "").strip()
        if not raw:
            return []

        # Allow pasting either JSON array or comma-separated variable names
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [str(item).strip().strip("{}") for item in parsed if str(item).strip()]
            except ValueError:
                pass

        items = []
        for part in re.split(r"[,\n]+", raw):
            cleaned = part.strip().strip("{}")
            if cleaned:
                if not re.fullmatch(r"[a-zA-Z0-9_]+", cleaned):
                    raise forms.ValidationError(
                        f"Invalid variable name '{cleaned}'. Use plain placeholder names like student_name, amount."
                    )
                items.append(cleaned)
        return items

    def clean_allowed_sender_roles(self):
        return list(self.cleaned_data.get("allowed_sender_roles") or [])

    def clean_allowed_recipient_types(self):
        return list(self.cleaned_data.get("allowed_recipient_types") or [])

    def save(self, commit=True):
        instance = super().save(commit=False)
        # Keep available_variables synced with placeholders used in body
        body_vars = _extract_placeholders_from_body(instance.body)
        if body_vars:
            existing = list(instance.available_variables or [])
            for v in body_vars:
                if v not in existing:
                    existing.append(v)
            instance.available_variables = existing
        if commit:
            instance.save()
        return instance