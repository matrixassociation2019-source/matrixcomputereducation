from django import forms
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q

from accounts.models import RoleChoices, User
from .models import Enquiry, FollowUpLog, Institution, OnlinePlatform, normalize_mobile


class InstitutionForm(forms.ModelForm):
    class Meta:
        model = Institution
        fields = [
            "name",
            "institution_type",
            "area",
            "address",
            "contact_person",
            "contact_no",
            "last_seminar_date",
            "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., D.G. Ruparel College"}),
            "institution_type": forms.Select(attrs={"class": "form-control"}),
            "area": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Dahisar East"}),
            "address": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "contact_person": forms.TextInput(attrs={"class": "form-control"}),
            "contact_no": forms.TextInput(attrs={"class": "form-control"}),
            "last_seminar_date": forms.DateInput(format="%Y-%m-%d", attrs={"class": "form-control", "type": "date"}),
        }


class EnquiryForm(forms.ModelForm):
    class Meta:
        model = Enquiry
        fields = [
            "name",
            "mobile_no",
            "alt_mobile_no",
            "email",
            "interested_courses",
            "preferred_center",
            "preferred_batch",
            "source",
            "online_platform",
            "institution",
            "referred_by_trainer",
            "referred_by_student_name",
            "referred_by_student_id",
            "status",
            "admission_probability",
            "assigned_counsellor",
            "assigned_telecaller",
            "next_followup_at",
            "notes",
            "qualification",
            "room_or_chawl",
            "building_name",
            "area_or_road",
            "landmark",
            "town_or_locality",
            "city",
            "state",
            "pincode",
            "receipt_no",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "mobile_no": forms.TextInput(attrs={"class": "form-control", "placeholder": "10-digit mobile number"}),
            "alt_mobile_no": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "interested_courses": forms.SelectMultiple(attrs={"class": "form-control"}),
            "preferred_center": forms.Select(attrs={"class": "form-control"}),
            "preferred_batch": forms.Select(attrs={"class": "form-control"}),
            "source": forms.Select(attrs={"class": "form-control"}),
            "online_platform": forms.Select(attrs={"class": "form-control"}),
            "institution": forms.Select(attrs={"class": "form-control"}),
            "referred_by_trainer": forms.Select(attrs={"class": "form-control"}),
            "referred_by_student_name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Referring student's full name"}),
            "referred_by_student_id": forms.TextInput(attrs={"class": "form-control", "placeholder": "Optional Student ID"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "admission_probability": forms.Select(attrs={"class": "form-control"}),
            "assigned_counsellor": forms.Select(attrs={"class": "form-control"}),
            "assigned_telecaller": forms.Select(attrs={"class": "form-control"}),
            "next_followup_at": forms.DateTimeInput(
                format="%Y-%m-%dT%H:%M",
                attrs={"class": "form-control", "type": "datetime-local"},
            ),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "qualification": forms.Select(attrs={"class": "form-control"}),
            "room_or_chawl": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., Room 4 / Flat 302 / Chawl No. 2"}),
            "building_name": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., Sai Krupa CHS / Wing B"}),
            "area_or_road": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., Station Road / Sector 3"}),
            "landmark": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., Near Railway Station / Temple"}),
            "town_or_locality": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., Virar East / Dahisar East"}),
            "city": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Mumbai / Vasai-Virar"}),
            "state": forms.TextInput(attrs={"class": "form-control", "placeholder": "Maharashtra"}),
            "pincode": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., 401305", "maxlength": "10"}),
            "receipt_no": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., REC-1024"}
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["next_followup_at"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]

        def _user_qs(role_name, current_id):
            q = Q(groups__name=role_name, is_active=True)
            if current_id:
                q |= Q(pk=current_id)
            return User.objects.filter(q).distinct().order_by("first_name", "username")

        self.fields["assigned_counsellor"].queryset = _user_qs(
            RoleChoices.COUNSELLOR, getattr(self.instance, "assigned_counsellor_id", None)
        )
        self.fields["assigned_telecaller"].queryset = _user_qs(
            RoleChoices.TELECALLER, getattr(self.instance, "assigned_telecaller_id", None)
        )
        self.fields["referred_by_trainer"].queryset = _user_qs(
            RoleChoices.TRAINER, getattr(self.instance, "referred_by_trainer_id", None)
        )

        op_q = Q(is_active=True)
        if getattr(self.instance, "online_platform_id", None):
            op_q |= Q(pk=self.instance.online_platform_id)
        self.fields["online_platform"].queryset = OnlinePlatform.objects.filter(op_q).distinct()

        inst_q = Q(is_active=True)
        if getattr(self.instance, "institution_id", None):
            inst_q |= Q(pk=self.instance.institution_id)
        self.fields["institution"].queryset = Institution.objects.filter(inst_q).distinct()

        if user and not user.is_manager:
            if self.instance.pk:
                self.fields["assigned_counsellor"].disabled = True
                self.fields["assigned_telecaller"].disabled = True
            elif user.is_counsellor:
                self.fields["assigned_counsellor"].initial = user
                self.fields["assigned_counsellor"].disabled = True
        if user and not (user.is_manager or user.is_counsellor):
            self.fields["receipt_no"].disabled = True

    def clean_mobile_no(self):
        raw = (self.cleaned_data.get("mobile_no") or "").strip()
        try:
            clean = normalize_mobile(raw)
        except DjangoValidationError as exc:
            raise forms.ValidationError(exc.messages[0])
        qs = Enquiry.objects.filter(mobile_no=clean)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("An enquiry with this mobile number already exists.")
        return clean

    def clean_receipt_no(self):
        return (self.cleaned_data.get("receipt_no") or "").strip().upper()

    def clean(self):
        cleaned_data = super().clean()
        source = cleaned_data.get("source")

        if source == Enquiry.Source.INTERNET:
            if not cleaned_data.get("online_platform"):
                self.add_error("online_platform", "Select the online platform (e.g., Instagram, Facebook, Google).")
            cleaned_data["institution"] = None
            cleaned_data["referred_by_trainer"] = None
            cleaned_data["referred_by_student_name"] = ""
            cleaned_data["referred_by_student_id"] = ""

        elif source == Enquiry.Source.SEMINAR:
            if not cleaned_data.get("institution"):
                self.add_error("institution", "Select the School or College where the seminar was held.")
            cleaned_data["online_platform"] = None
            cleaned_data["referred_by_trainer"] = None
            cleaned_data["referred_by_student_name"] = ""
            cleaned_data["referred_by_student_id"] = ""

        elif source == Enquiry.Source.TRAINER_REFERRAL:
            if not cleaned_data.get("referred_by_trainer"):
                self.add_error("referred_by_trainer", "Select which Trainer referred this student.")
            cleaned_data["online_platform"] = None
            cleaned_data["institution"] = None
            cleaned_data["referred_by_student_name"] = ""
            cleaned_data["referred_by_student_id"] = ""

        elif source == Enquiry.Source.STUDENT_REFERRAL:
            if not cleaned_data.get("referred_by_student_name"):
                self.add_error("referred_by_student_name", "Enter the referring student's name.")
            cleaned_data["online_platform"] = None
            cleaned_data["institution"] = None
            cleaned_data["referred_by_trainer"] = None

        else:
            cleaned_data["online_platform"] = None
            cleaned_data["institution"] = None
            cleaned_data["referred_by_trainer"] = None
            cleaned_data["referred_by_student_name"] = ""
            cleaned_data["referred_by_student_id"] = ""

        return cleaned_data


class BulkLeadUploadForm(forms.Form):
    csv_file = forms.FileField(
        widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".csv"}),
        help_text="CSV columns: name, mobile_no, alt_mobile_no, notes",
    )
    source = forms.ChoiceField(
        choices=Enquiry.Source.choices,
        initial=Enquiry.Source.SEMINAR,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    institution = forms.ModelChoiceField(
        queryset=Institution.objects.filter(is_active=True),
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    online_platform = forms.ModelChoiceField(
        queryset=OnlinePlatform.objects.filter(is_active=True),
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    assigned_telecaller = forms.ModelChoiceField(
        queryset=User.objects.none(),
        widget=forms.Select(attrs={"class": "form-control"}),
        required=True,
    )
    assigned_counsellor = forms.ModelChoiceField(
        queryset=User.objects.none(),
        widget=forms.Select(attrs={"class": "form-control"}),
        required=False,
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assigned_telecaller"].queryset = User.objects.filter(
            groups__name=RoleChoices.TELECALLER, is_active=True
        ).distinct().order_by("first_name", "username")
        self.fields["assigned_counsellor"].queryset = User.objects.filter(
            groups__name=RoleChoices.COUNSELLOR, is_active=True
        ).distinct().order_by("first_name", "username")

        if user and not user.is_manager and user.is_counsellor:
            self.fields["assigned_counsellor"].initial = user
            self.fields["assigned_counsellor"].disabled = True

    def clean(self):
        cleaned = super().clean()
        source = cleaned.get("source")
        if source == Enquiry.Source.SEMINAR:
            cleaned["online_platform"] = None
        elif source == Enquiry.Source.INTERNET:
            cleaned["institution"] = None
        else:
            cleaned["institution"] = None
            cleaned["online_platform"] = None
        return cleaned


class FollowUpLogForm(forms.ModelForm):
    class Meta:
        model = FollowUpLog
        fields = ["call_outcome", "next_followup_at", "remarks"]
        widgets = {
            "call_outcome": forms.Select(attrs={"class": "form-control"}),
            "next_followup_at": forms.DateTimeInput(
                format="%Y-%m-%dT%H:%M",
                attrs={"class": "form-control", "type": "datetime-local"},
            ),
            "remarks": forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Call summary..."}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["next_followup_at"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]


class ManagerReassignForm(forms.Form):
    assigned_counsellor = forms.ModelChoiceField(
        queryset=User.objects.filter(groups__name=RoleChoices.COUNSELLOR, is_active=True).distinct(),
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    assigned_telecaller = forms.ModelChoiceField(
        queryset=User.objects.filter(groups__name=RoleChoices.TELECALLER, is_active=True).distinct(),
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
    )