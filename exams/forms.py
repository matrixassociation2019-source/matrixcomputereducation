from django import forms
from students.models import StudentCourse
from .models import Certificate, ExamType, StudentExam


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


class StudentExamRegistrationForm(forms.ModelForm):
    """Only lists StudentCourses whose completion_date is filled."""
    class Meta:
        model = StudentExam
        fields = [
            "student_course",
            "exam_type",
            "scheduled_date",
            "exam_fee",
            "exam_fee_status",
            "exam_fee_mode",
            "remarks",
        ]
        widgets = {
            "student_course": forms.Select(attrs={"class": "form-control"}),
            "exam_type": forms.Select(attrs={"class": "form-control"}),
            "scheduled_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "exam_fee": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            "exam_fee_status": forms.Select(attrs={"class": "form-control"}),
            "exam_fee_mode": forms.Select(attrs={"class": "form-control"}),
            "remarks": forms.TextInput(attrs={"class": "form-control", "placeholder": "Optional note..."}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["student_course"].queryset = (
            StudentCourse.objects.filter(completion_date__isnull=False)
            .select_related("student", "course", "center")
            .order_by("-completion_date", "student__name")
        )
        self.fields["student_course"].label_from_instance = (
            lambda obj: (
                f"{obj.student.name} ({obj.student.short_id}) — {obj.course.code} "
                f"[Completed: {obj.completion_date.strftime('%d %b %Y')}]"
                + (f" ⚠ Main Fee Due: ₹{obj.student.remaining_fee}" if obj.student.remaining_fee > 0 else "")
            )
        )
        self.fields["exam_type"].queryset = ExamType.objects.filter(is_active=True)


class TrainerTheoryMarksForm(forms.ModelForm):
    """Trainers enter Theory marks (0–30) only."""
    class Meta:
        model = StudentExam
        fields = ["theory_marks", "remarks"]
        widgets = {
            "theory_marks": forms.NumberInput(attrs={"class": "form-control", "min": "0", "max": "30"}),
            "remarks": forms.TextInput(attrs={"class": "form-control", "placeholder": "Theory remark..."}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.exam_type_id:
            max_t = self.instance.exam_type.max_theory_marks
            self.fields["theory_marks"].widget.attrs["max"] = str(max_t)
            self.fields["theory_marks"].label = f"Theory Marks (Out of {max_t})"


class ExamManagerEvaluationForm(forms.ModelForm):
    """Exam Manager & Manager review/edit Theory marks, set Practical marks (0–70), and manage ₹250 Exam Fee."""
    class Meta:
        model = StudentExam
        fields = [
            "scheduled_date",
            "exam_date",
            "status",
            "theory_marks",
            "practical_marks",
            "exam_fee",
            "exam_fee_status",
            "exam_fee_mode",
            "remarks",
        ]
        widgets = {
            "scheduled_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "exam_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "theory_marks": forms.NumberInput(attrs={"class": "form-control", "min": "0", "max": "30"}),
            "practical_marks": forms.NumberInput(attrs={"class": "form-control", "min": "0", "max": "70"}),
            "exam_fee": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            "exam_fee_status": forms.Select(attrs={"class": "form-control"}),
            "exam_fee_mode": forms.Select(attrs={"class": "form-control"}),
            "remarks": forms.TextInput(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.exam_type_id:
            max_t = self.instance.exam_type.max_theory_marks
            max_p = self.instance.exam_type.max_practical_marks
            self.fields["theory_marks"].widget.attrs["max"] = str(max_t)
            self.fields["practical_marks"].widget.attrs["max"] = str(max_p)
            self.fields["theory_marks"].label = f"Theory Marks (Out of {max_t})"
            self.fields["practical_marks"].label = f"Practical Marks (Out of {max_p})"


class CertificateStatusForm(forms.ModelForm):
    class Meta:
        model = Certificate
        fields = ["status", "handover_date", "remarks"]
        widgets = {
            "status": forms.Select(attrs={"class": "form-control"}),
            "handover_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "remarks": forms.TextInput(attrs={"class": "form-control", "placeholder": "Collected by self / parent..."}),
        }