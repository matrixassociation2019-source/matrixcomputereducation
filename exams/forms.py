from django import forms
from accounts.models import RoleChoices, User
from centers.models import Center
from students.models import StudentCourse
from .models import ExamSession, ExamType, StudentExam, TrainerFeeHandover


class ExamTypeForm(forms.ModelForm):
    class Meta:
        model = ExamType
        fields = [
            "name",
            "code",
            "max_theory_marks",
            "max_practical_marks",
            "passing_marks",
            "default_exam_fee",
            "grants_certificate",
            "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Final Course Exam"}),
            "code": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., FINAL"}),
            "max_theory_marks": forms.NumberInput(attrs={"class": "form-control", "min": "0", "max": "100"}),
            "max_practical_marks": forms.NumberInput(attrs={"class": "form-control", "min": "0", "max": "100"}),
            "passing_marks": forms.NumberInput(attrs={"class": "form-control", "min": "1", "max": "100"}),
            "default_exam_fee": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
        }


class ExamSessionForm(forms.ModelForm):
    class Meta:
        model = ExamSession
        fields = ["title", "exam_date", "start_time", "end_time", "assigned_trainer", "center", "status", "remarks"]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Saturday Evening Exam"}),
            "exam_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "start_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
            "end_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
            "assigned_trainer": forms.Select(attrs={"class": "form-control"}),
            "center": forms.Select(attrs={"class": "form-control"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "remarks": forms.TextInput(attrs={"class": "form-control", "placeholder": "Room / batch instructions..."}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["center"].queryset = Center.objects.filter(is_active=True)
        self.fields["assigned_trainer"].queryset = User.objects.filter(
            groups__name__in=[RoleChoices.TRAINER, RoleChoices.EXAM_MANAGER, RoleChoices.MANAGER],
            is_active=True,
        ).distinct().order_by("first_name", "username")


class StudentExamRegistrationForm(forms.ModelForm):
    """Used by Trainers, Exam Managers, and Managers to register completed students + assign practical + collect ₹250."""
    class Meta:
        model = StudentExam
        fields = [
            "session",
            "student_course",
            "practical_topic",
            "exam_fee",
            "exam_fee_status",
            "exam_fee_mode",
            "fee_collected_by",
            "remarks",
            "exam_receipt_no",
        ]
        widgets = {
            "session": forms.Select(attrs={"class": "form-control"}),
            "student_course": forms.Select(attrs={"class": "form-control"}),
            "practical_topic": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., Tally GST Billing + Balance Sheet / Excel Dashboard"}
            ),
            "exam_fee": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            "exam_fee_status": forms.Select(attrs={"class": "form-control"}),
            "exam_fee_mode": forms.Select(attrs={"class": "form-control"}),
            "fee_collected_by": forms.Select(attrs={"class": "form-control"}),
            "remarks": forms.TextInput(attrs={"class": "form-control", "placeholder": "Optional note..."}),
            "exam_receipt_no": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., EXM-2045"}
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["session"].queryset = ExamSession.objects.filter(
            status=ExamSession.Status.SCHEDULED
        ).select_related("assigned_trainer")

        sc_qs = (
            StudentCourse.objects.filter(completion_date__isnull=False)
            .select_related("student", "course", "trainer")
            .order_by("-completion_date", "student__name")
        )
        # Trainers register their own completed students
        if user and user.is_trainer and not (user.is_manager or user.is_exam_manager):
            sc_qs = sc_qs.filter(trainer=user)
            self.fields["fee_collected_by"].queryset = User.objects.filter(pk=user.pk)
            self.fields["fee_collected_by"].initial = user
        else:
            self.fields["fee_collected_by"].queryset = User.objects.filter(
                groups__name__in=[RoleChoices.TRAINER, RoleChoices.EXAM_MANAGER, RoleChoices.MANAGER],
                is_active=True,
            ).distinct().order_by("first_name", "username")

        self.fields["student_course"].queryset = sc_qs
        self.fields["student_course"].label_from_instance = (
            lambda obj: (
                f"{obj.student.name} ({obj.student.short_id}) — {obj.course.code} "
                f"[Done: {obj.completion_date.strftime('%d %b %Y')}]"
                + (" [Exam Fee Pre-Paid in Main Fee]" if obj.exam_fee_included else " [₹250 Separate]")
                + (f" ⚠ Main Fee Due: ₹{obj.student.remaining_fee}" if obj.student.remaining_fee > 0 else "")
            )
        )
        if user and not (user.is_manager or user.is_trainer):
            self.fields["exam_receipt_no"].disabled = True

    def clean_exam_receipt_no(self):
        return (self.cleaned_data.get("exam_receipt_no") or "").strip().upper()


class ExamManagerEvaluateForm(forms.ModelForm):
    """Full review/edit form for Exam Manager & Manager."""
    class Meta:
        model = StudentExam
        fields = [
            "session",
            "practical_topic",
            "status",
            "theory_marks",
            "practical_marks",
            "exam_fee",
            "exam_fee_status",
            "exam_fee_mode",
            "fee_collected_by",
            "remarks",
            "exam_receipt_no"
        ]
        widgets = {
            "session": forms.Select(attrs={"class": "form-control"}),
            "practical_topic": forms.TextInput(attrs={"class": "form-control"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "theory_marks": forms.NumberInput(attrs={"class": "form-control", "min": "0", "max": "30"}),
            "practical_marks": forms.NumberInput(attrs={"class": "form-control", "min": "0", "max": "70"}),
            "exam_fee": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            "exam_fee_status": forms.Select(attrs={"class": "form-control"}),
            "exam_fee_mode": forms.Select(attrs={"class": "form-control"}),
            "fee_collected_by": forms.Select(attrs={"class": "form-control"}),
            "remarks": forms.TextInput(attrs={"class": "form-control"}),
            "exam_receipt_no": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., EXM-2045"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fee_collected_by"].queryset = User.objects.filter(
            groups__name__in=[RoleChoices.TRAINER, RoleChoices.EXAM_MANAGER, RoleChoices.MANAGER],
            is_active=True,
        ).distinct().order_by("first_name", "username")
        if self.instance and self.instance.exam_type_id:
            et = self.instance.exam_type
            self.fields["theory_marks"].widget.attrs["max"] = str(et.max_theory_marks)
            self.fields["practical_marks"].widget.attrs["max"] = str(et.max_practical_marks)
            self.fields["theory_marks"].label = f"Theory Marks (Out of {et.max_theory_marks})"
            self.fields["practical_marks"].label = f"Practical Marks (Out of {et.max_practical_marks})"


class TrainerFeeHandoverForm(forms.ModelForm):
    class Meta:
        model = TrainerFeeHandover
        fields = ["trainer", "amount", "handover_date", "payment_mode", "remarks"]
        widgets = {
            "trainer": forms.Select(attrs={"class": "form-control"}),
            "amount": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "1"}),
            "handover_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "payment_mode": forms.Select(attrs={"class": "form-control"}),
            "remarks": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Saturday batch exam cash"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["trainer"].queryset = User.objects.filter(
            groups__name__in=[RoleChoices.TRAINER, RoleChoices.EXAM_MANAGER, RoleChoices.MANAGER],
            is_active=True,
        ).distinct().order_by("first_name", "username")