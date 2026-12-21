from decimal import Decimal
from django import forms
from django.forms import inlineformset_factory

from accounts.models import FeeChangeRequest, RoleChoices, User
from centers.models import Batch, Center
from courses.models import Course
from .models import (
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

        raw_batch_id = self.data.get(batch_key) if self.is_bound else getattr(self.instance, "batch_id", None)
        raw_center_id = self.data.get(center_key) if self.is_bound else getattr(self.instance, "center_id", None)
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


class StudentAdmissionForm(forms.ModelForm):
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
            "pincode"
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
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["counsellor"].queryset = User.objects.filter(
            groups__name=RoleChoices.COUNSELLOR, is_active=True
        ).distinct()
        if user and user.is_counsellor and not user.is_manager:
            self.fields["counsellor"].initial = user
            self.fields["counsellor"].disabled = True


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
    """Used by Batch Manager & Manager to update Center, Batch, Trainer, Status, or Completion Date."""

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

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._configure_shift_trainers()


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


class StudentManagerEditForm(forms.ModelForm):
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
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["counsellor"].queryset = User.objects.filter(
            groups__name=RoleChoices.COUNSELLOR, is_active=True
        ).distinct()


class StudentTrainerEditForm(forms.ModelForm):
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
        }


class StudentCounsellorEditForm(StudentTrainerEditForm):
    """Counsellors can edit full student record (including joining date & status), but NOT fees."""

    class Meta(StudentTrainerEditForm.Meta):
        fields = StudentTrainerEditForm.Meta.fields + ["joining_date", "status"]
        widgets = {
            **StudentTrainerEditForm.Meta.widgets,
            "joining_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "status": forms.Select(attrs={"class": "form-control"}),
        }