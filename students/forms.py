from decimal import Decimal
from django import forms
from django.forms import inlineformset_factory
from django.db.models import Q
from accounts.models import FeeChangeRequest, RoleChoices, User, LeadSourceChoices
from centers.models import Batch, Center
from courses.models import Course
from enquiries.models import Institution, OnlinePlatform
from .models import (
    BatchTransferRequest,
    CourseExtensionRequest,
    Installment,
    InstallmentSchedule,
    Student,
    StudentCourse,
)
from .utils import get_available_trainers_for_batch


class _ShiftAwareTrainerMixin:
    """
    Shared mixin for any form with `batch`, `center`, and `trainer`:
    - Shows only trainers whose active StaffShift covers the selected batch timing (and center)
      AND who are assigned to teach the selected course (via Employee.teaching_courses).
    - Falls back to shift-available trainers if no trainer is mapped to that course yet.
    - Always keeps `trainer` optional (required=False) so "No trainer is available"
      saves cleanly as None with zero validation errors.
    - Works in both standalone forms and inline formsets (using add_prefix).
    """

    def _configure_shift_trainers(self):
        if "center" in self.fields:
            self.fields["center"].queryset = Center.objects.filter(is_active=True)
        if "batch" in self.fields:
            self.fields["batch"].queryset = Batch.objects.filter(is_active=True)
        if "trainer" not in self.fields:
            return

        self.fields["trainer"].required = False

        batch_key = self.add_prefix("batch")
        center_key = self.add_prefix("center")
        course_key = self.add_prefix("course")

        if self.is_bound and not self.fields["batch"].disabled:
            raw_batch_id = self.data.get(batch_key)
        else:
            raw_batch_id = getattr(self.instance, "batch_id", None)

        if self.is_bound and not self.fields["center"].disabled:
            raw_center_id = self.data.get(center_key)
        else:
            raw_center_id = getattr(self.instance, "center_id", None)

        if self.is_bound and "course" in self.fields:
            raw_course_id = self.data.get(course_key)
        else:
            raw_course_id = getattr(self.instance, "course_id", None)

        batch_id = int(raw_batch_id) if str(raw_batch_id or "").isdigit() else None
        center_id = int(raw_center_id) if str(raw_center_id or "").isdigit() else None
        course_id = int(raw_course_id) if str(raw_course_id or "").isdigit() else None

        if batch_id:
            batch_obj = Batch.objects.filter(pk=batch_id).first()
            available_qs = get_available_trainers_for_batch(
                batch_obj, center_id=center_id, course_id=course_id
            )

            # Preserve an already-assigned trainer on existing records if batch & course weren't changed
            if (
                self.instance
                and self.instance.pk
                and self.instance.trainer_id
                and (
                    not self.is_bound
                    or (
                        batch_id == self.instance.batch_id
                        and (not course_id or course_id == self.instance.course_id)
                    )
                )
            ):
                available_qs = (available_qs | User.objects.filter(pk=self.instance.trainer_id)).distinct()

            self.fields["trainer"].queryset = available_qs
            self.fields["trainer"].empty_label = (
                "--------- Select Available Trainer ---------"
                if available_qs.exists()
                else "No trainer is available"
            )
        else:
            # No batch selected yet: keep dropdown empty unless preserving an existing saved trainer
            if self.instance and self.instance.pk and self.instance.trainer_id:
                self.fields["trainer"].queryset = User.objects.filter(pk=self.instance.trainer_id)
            else:
                self.fields["trainer"].queryset = User.objects.none()
            self.fields["trainer"].empty_label = "Select a batch first"

LEAD_SOURCE_FIELDS = [
    "lead_source",
    "online_platform",
    "institution",
    "referred_by_trainer",
    "referred_by_student_name",
    "referred_by_student_id",
]

LEAD_SOURCE_WIDGETS = {
    "lead_source": forms.Select(attrs={"class": "form-control"}),
    "online_platform": forms.Select(attrs={"class": "form-control"}),
    "institution": forms.Select(attrs={"class": "form-control"}),
    "referred_by_trainer": forms.Select(attrs={"class": "form-control"}),
    "referred_by_student_name": forms.TextInput(
        attrs={"class": "form-control", "placeholder": "Referring student's full name"}
    ),
    "referred_by_student_id": forms.TextInput(
        attrs={"class": "form-control", "placeholder": "Optional Student ID"}
    ),
}


class _LeadSourceMixin:
    """
    Mirrors EnquiryForm's active dropdown querysets and conditional validation.
    Also keeps an inactive option selectable if an older student/enquiry already uses it.
    """
    def _configure_lead_source_fields(self):
        def _selected_pk(field_name):
            val = getattr(self.instance, f"{field_name}_id", None) or self.initial.get(field_name)
            return getattr(val, "pk", val)

        if "referred_by_trainer" in self.fields:
            tid = _selected_pk("referred_by_trainer")
            qs = User.objects.filter(groups__name=RoleChoices.TRAINER, is_active=True)
            if tid:
                qs = User.objects.filter(Q(groups__name=RoleChoices.TRAINER, is_active=True) | Q(pk=tid))
            self.fields["referred_by_trainer"].queryset = qs.distinct().order_by("first_name", "username")

        if "online_platform" in self.fields:
            oid = _selected_pk("online_platform")
            qs = OnlinePlatform.objects.filter(is_active=True)
            if oid:
                qs = OnlinePlatform.objects.filter(Q(is_active=True) | Q(pk=oid))
            self.fields["online_platform"].queryset = qs.distinct().order_by("name")

        if "institution" in self.fields:
            iid = _selected_pk("institution")
            qs = Institution.objects.filter(is_active=True)
            if iid:
                qs = Institution.objects.filter(Q(is_active=True) | Q(pk=iid))
            self.fields["institution"].queryset = qs.distinct().order_by("name")

    def _clean_lead_source(self, cleaned_data):
        source = cleaned_data.get("lead_source")

        if source == LeadSourceChoices.INTERNET:
            if not cleaned_data.get("online_platform"):
                self.add_error("online_platform", "Select the online platform (e.g., Instagram, Facebook, Google).")
            cleaned_data["institution"] = None
            cleaned_data["referred_by_trainer"] = None
            cleaned_data["referred_by_student_name"] = ""
            cleaned_data["referred_by_student_id"] = ""

        elif source == LeadSourceChoices.SEMINAR:
            if not cleaned_data.get("institution"):
                self.add_error("institution", "Select the School or College where the seminar was held.")
            cleaned_data["online_platform"] = None
            cleaned_data["referred_by_trainer"] = None
            cleaned_data["referred_by_student_name"] = ""
            cleaned_data["referred_by_student_id"] = ""

        elif source == LeadSourceChoices.TRAINER_REFERRAL:
            if not cleaned_data.get("referred_by_trainer"):
                self.add_error("referred_by_trainer", "Select which Trainer referred this student.")
            cleaned_data["online_platform"] = None
            cleaned_data["institution"] = None
            cleaned_data["referred_by_student_name"] = ""
            cleaned_data["referred_by_student_id"] = ""

        elif source == LeadSourceChoices.STUDENT_REFERRAL:
            if not cleaned_data.get("referred_by_student_name"):
                self.add_error("referred_by_student_name", "Enter the referring student's name.")
            cleaned_data["online_platform"] = None
            cleaned_data["institution"] = None
            cleaned_data["referred_by_trainer"] = None

        else:
            # Walk-in, Pulling, Banner, Roadshow, D2D, House Call, Calling Lead, Other, or blank
            cleaned_data["online_platform"] = None
            cleaned_data["institution"] = None
            cleaned_data["referred_by_trainer"] = None
            cleaned_data["referred_by_student_name"] = ""
            cleaned_data["referred_by_student_id"] = ""

        return cleaned_data

class StudentAdmissionForm(_LeadSourceMixin,forms.ModelForm):
    # Optional first payment collected at the time of admission
    initial_payment_amount = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        min_value=Decimal("0.00"),
        initial=Decimal("0.00"),
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
        label="Initial Fee Paid Today (₹)",
    )
    initial_payment_mode = forms.ChoiceField(
        choices=Installment.PaymentMode.choices,
        required=False,
        initial=Installment.PaymentMode.CASH,
        widget=forms.Select(attrs={"class": "form-control"}),
        label="Payment Mode",
    )

    class Meta:
        model = Student
        fields = [
            "photo",
            "name",
            "mobile_no",
            "alt_mobile_no",
            "email",
            "date_of_birth",
            "qualification",
            "address",
            "guardian_name",
            "guardian_mobile",
            "counsellor",
            "joining_date",
            "status",
            "official_fee",
            "discount_percent",
            "discount_cash",
            "room_or_chawl",
            "building_name",
            "area_or_road",
            "landmark",
            "town_or_locality",
            "city",
            "state",
            "pincode",
            *LEAD_SOURCE_FIELDS,
            "receipt_no"
        ]
        widgets = {
            "photo": forms.ClearableFileInput(attrs={"class": "form-control", "accept": "image/*"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "mobile_no": forms.TextInput(attrs={"class": "form-control"}),
            "alt_mobile_no": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "date_of_birth": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "qualification": forms.Select(attrs={"class": "form-control"}),
            "address": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "guardian_name": forms.TextInput(attrs={"class": "form-control"}),
            "guardian_mobile": forms.TextInput(attrs={"class": "form-control"}),
            "counsellor": forms.Select(attrs={"class": "form-control"}),
            "joining_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "official_fee": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "readonly": "readonly"}),
            "discount_percent": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0", "max": "100"}),
            "discount_cash": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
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
            **LEAD_SOURCE_WIDGETS,
            "receipt_no": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., ADM-1024"}
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["counsellor"].queryset = User.objects.filter(
            groups__name=RoleChoices.COUNSELLOR, is_active=True
        ).distinct()
        if user and user.is_counsellor and not user.is_manager:
            self.fields["counsellor"].initial = user
            self.fields["counsellor"].disabled = True
        self._configure_lead_source_fields()

    def clean_receipt_no(self):
        return (self.cleaned_data.get("receipt_no") or "").strip().upper()
    def clean(self):
        cleaned_data = super().clean()
        cleaned_data = self._clean_lead_source(cleaned_data)
        return cleaned_data


class StudentCourseForm(_ShiftAwareTrainerMixin, forms.ModelForm):
    class Meta:
        model = StudentCourse
        fields = ["course", "status", "center", "batch", "trainer", "start_date", "exam_fee_included"]
        widgets = {
            "course": forms.Select(attrs={"class": "form-control course-select"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "center": forms.Select(attrs={"class": "form-control"}),
            "batch": forms.Select(attrs={"class": "form-control"}),
            "trainer": forms.Select(attrs={"class": "form-control"}),
            "start_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["course"].queryset = Course.objects.filter(is_active=True)
        default_choices = [
            (StudentCourse.Status.ACTIVE, "Ongoing (Start Now)"),
            (StudentCourse.Status.PENDING, "Pending (Start Later)"),
        ]
        if self.instance and self.instance.pk and self.instance.status not in (
            StudentCourse.Status.ACTIVE,
            StudentCourse.Status.PENDING,
        ):
            self.fields["status"].choices = StudentCourse.Status.choices
        else:
            self.fields["status"].choices = default_choices

        self._configure_shift_trainers()


class StudentCourseBatchForm(_ShiftAwareTrainerMixin, forms.ModelForm):
    """
    Used by Manager, Batch Manager & Course Manager to update Trainer, Status, or Completion Date.
    Center and Batch are locked for non-Managers (must go through BatchTransferRequest).
    """

    class Meta:
        model = StudentCourse
        fields = ["center", "batch", "trainer", "status", "start_date", "completion_date", "exam_fee_included"]
        widgets = {
            "center": forms.Select(attrs={"class": "form-control"}),
            "batch": forms.Select(attrs={"class": "form-control"}),
            "trainer": forms.Select(attrs={"class": "form-control"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "start_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "completion_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user and not user.is_manager:
            self.fields["center"].disabled = True
            self.fields["batch"].disabled = True
        self._configure_shift_trainers()


class BatchTransferRequestForm(forms.Form):
    """
    Uses field names `center`, `batch`, `trainer` so existing `trainer_filter.js`
    automatically filters available shift/course trainers on selection.
    """
    center = forms.ModelChoiceField(
        queryset=Center.objects.filter(is_active=True).order_by("name"),
        widget=forms.Select(attrs={"class": "form-control"}),
        label="New Center",
    )
    batch = forms.ModelChoiceField(
        queryset=Batch.objects.filter(is_active=True).order_by("start_time", "name"),
        widget=forms.Select(attrs={"class": "form-control"}),
        label="New Batch",
    )
    trainer = forms.ModelChoiceField(
        queryset=User.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
        label="New Trainer (Optional)",
    )
    reason = forms.CharField(
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "Explain why the student needs to change center or batch...",
            }
        ),
        label="Reason for Transfer",
    )

    def __init__(self, *args, student_course: StudentCourse = None, **kwargs):
        self.student_course = student_course
        super().__init__(*args, **kwargs)

        if not self.is_bound and student_course:
            self.initial.setdefault("center", student_course.center_id)
            self.initial.setdefault("batch", student_course.batch_id)
            self.initial.setdefault("trainer", student_course.trainer_id)

        raw_batch_id = self.data.get("batch") if self.is_bound else (student_course.batch_id if student_course else None)
        raw_center_id = self.data.get("center") if self.is_bound else (student_course.center_id if student_course else None)

        batch_id = int(raw_batch_id) if str(raw_batch_id or "").isdigit() else None
        center_id = int(raw_center_id) if str(raw_center_id or "").isdigit() else None
        course_id = student_course.course_id if student_course else None

        if batch_id:
            batch_obj = Batch.objects.filter(pk=batch_id).first()
            available_qs = get_available_trainers_for_batch(
                batch_obj, center_id=center_id, course_id=course_id
            )
            if (
                student_course
                and student_course.trainer_id
                and batch_id == student_course.batch_id
                and center_id == student_course.center_id
            ):
                available_qs = (available_qs | User.objects.filter(pk=student_course.trainer_id)).distinct()

            self.fields["trainer"].queryset = available_qs
            self.fields["trainer"].empty_label = (
                "--------- Select Available Trainer ---------"
                if available_qs.exists()
                else "No trainer is available"
            )
        else:
            self.fields["trainer"].queryset = User.objects.none()
            self.fields["trainer"].empty_label = "Select a batch first"

    def clean_reason(self):
        reason = (self.cleaned_data.get("reason") or "").strip()
        if not reason:
            raise forms.ValidationError("Please provide a reason for the transfer.")
        return reason

    def clean(self):
        cleaned = super().clean()
        new_center = cleaned.get("center")
        new_batch = cleaned.get("batch")
        if self.student_course and new_center and new_batch:
            if (
                new_center.pk == self.student_course.center_id
                and new_batch.pk == self.student_course.batch_id
            ):
                raise forms.ValidationError(
                    "Select a different Center or Batch. The student is already assigned to this Center and Batch."
                )
        return cleaned


class StartPendingCourseForm(_ShiftAwareTrainerMixin, forms.ModelForm):
    """Assigns Center, Batch, Trainer, and Start Date when starting a Pending course."""

    class Meta:
        model = StudentCourse
        fields = ["center", "batch", "trainer", "start_date"]
        widgets = {
            "center": forms.Select(attrs={"class": "form-control", "required": "required"}),
            "batch": forms.Select(attrs={"class": "form-control", "required": "required"}),
            "trainer": forms.Select(attrs={"class": "form-control"}),
            "start_date": forms.DateInput(attrs={"class": "form-control", "type": "date", "required": "required"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["center"].required = True
        self.fields["batch"].required = True
        self.fields["start_date"].required = True
        self._configure_shift_trainers()


class CourseExtensionRequestForm(forms.ModelForm):
    class Meta:
        model = CourseExtensionRequest
        fields = ["extra_days", "reason"]
        widgets = {
            "extra_days": forms.NumberInput(attrs={"class": "form-control", "min": "1", "max": "180", "placeholder": "e.g., 7"}),
            "reason": forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Explain why extra working days are needed..."}),
        }


StudentCourseFormSet = inlineformset_factory(
    Student,
    StudentCourse,
    form=StudentCourseForm,
    extra=1,
    can_delete=True,
)


class InstallmentScheduleForm(forms.ModelForm):
    class Meta:
        model = InstallmentSchedule
        fields = ["due_date", "amount", "remarks"]
        widgets = {
            "due_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "amount": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "1"}),
            "remarks": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., 2nd Installment"}),
        }


InstallmentScheduleFormSet = inlineformset_factory(
    Student,
    InstallmentSchedule,
    form=InstallmentScheduleForm,
    extra=1,
    can_delete=True,
)


class InstallmentForm(forms.ModelForm):
    class Meta:
        model = Installment
        fields = ["amount", "payment_date", "payment_mode", "remarks"]
        widgets = {
            "amount": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "1"}),
            "payment_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "payment_mode": forms.Select(attrs={"class": "form-control"}),
            "remarks": forms.TextInput(attrs={"class": "form-control", "placeholder": "UPI Ref / Note"}),
        }


class FeeChangeRequestCreateForm(forms.ModelForm):
    class Meta:
        model = FeeChangeRequest
        fields = ["requested_amount", "reason"]
        widgets = {
            "requested_amount": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            "reason": forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Explain why the locked fee needs to be changed..."}),
        }


class StudentManagerEditForm(_LeadSourceMixin,forms.ModelForm):
    class Meta:
        model = Student
        fields = [
            "photo",
            "name",
            "mobile_no",
            "alt_mobile_no",
            "email",
            "date_of_birth",
            "qualification",
            "address",
            "guardian_name",
            "guardian_mobile",
            "counsellor",
            "joining_date",
            "status",
            "official_fee",
            "discount_percent",
            "discount_cash",
            "is_fee_locked",
            "room_or_chawl",
            "building_name",
            "area_or_road",
            "landmark",
            "town_or_locality",
            "city",
            "state",
            "pincode",
            *LEAD_SOURCE_FIELDS,
            "receipt_no"
        ]
        widgets = {
            "photo": forms.ClearableFileInput(attrs={"class": "form-control", "accept": "image/*"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "mobile_no": forms.TextInput(attrs={"class": "form-control"}),
            "alt_mobile_no": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "date_of_birth": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "qualification": forms.Select(attrs={"class": "form-control"}),
            "address": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "guardian_name": forms.TextInput(attrs={"class": "form-control"}),
            "guardian_mobile": forms.TextInput(attrs={"class": "form-control"}),
            "counsellor": forms.Select(attrs={"class": "form-control"}),
            "joining_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "official_fee": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            "discount_percent": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0", "max": "100"}),
            "discount_cash": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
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
            **LEAD_SOURCE_WIDGETS,
            "receipt_no": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., ADM-1024"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["counsellor"].queryset = User.objects.filter(
            groups__name=RoleChoices.COUNSELLOR, is_active=True
        ).distinct()
        self._configure_lead_source_fields()

    def clean_receipt_no(self):
        return (self.cleaned_data.get("receipt_no") or "").strip().upper()
    def clean(self):
        cleaned_data = super().clean()
        cleaned_data = self._clean_lead_source(cleaned_data)
        return cleaned_data


class StudentTrainerEditForm(_LeadSourceMixin, forms.ModelForm):
    """Trainers can edit basic student profile info only (no fees, no status)."""

    class Meta:
        model = Student
        fields = [
            "photo",
            "name",
            "mobile_no",
            "alt_mobile_no",
            "email",
            "date_of_birth",
            "qualification",
            "address",
            "guardian_name",
            "guardian_mobile",
            "room_or_chawl",
            "building_name",
            "area_or_road",
            "landmark",
            "town_or_locality",
            "city",
            "state",
            "pincode",
            *LEAD_SOURCE_FIELDS,
        ]
        widgets = {
            "photo": forms.ClearableFileInput(attrs={"class": "form-control", "accept": "image/*"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "mobile_no": forms.TextInput(attrs={"class": "form-control"}),
            "alt_mobile_no": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "date_of_birth": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "qualification": forms.Select(attrs={"class": "form-control"}),
            "address": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "guardian_name": forms.TextInput(attrs={"class": "form-control"}),
            "guardian_mobile": forms.TextInput(attrs={"class": "form-control"}),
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
            **LEAD_SOURCE_WIDGETS,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._configure_lead_source_fields()

    def clean(self):
        cleaned_data = super().clean()
        return self._clean_lead_source(cleaned_data)


class StudentCounsellorEditForm(StudentTrainerEditForm):
    """Counsellors can edit full student record (including joining date & status), but NOT fees."""

    class Meta(StudentTrainerEditForm.Meta):
        fields = StudentTrainerEditForm.Meta.fields + ["joining_date", "status", "receipt_no"]
        widgets = {
            **StudentTrainerEditForm.Meta.widgets,
            "joining_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "receipt_no": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., ADM-1024"}
            ),
        }

    def clean_receipt_no(self):
        return (self.cleaned_data.get("receipt_no") or "").strip().upper()