from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from students.models import StudentCourse


class ExamType(models.Model):
    """Configurable exam types (e.g., Final Course Exam, Module Test, Re-Exam)."""
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=20, unique=True, help_text="e.g., FINAL, MOD1, REEXAM")
    max_theory_marks = models.PositiveSmallIntegerField(default=30)
    max_practical_marks = models.PositiveSmallIntegerField(default=70)
    passing_marks = models.PositiveSmallIntegerField(default=40)
    default_exam_fee = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("250.00"), validators=[MinValueValidator(0)]
    )
    grants_certificate = models.BooleanField(
        default=True,
        help_text="Only passed exams with this enabled can generate a final Certificate.",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def clean(self):
        if (self.max_theory_marks or 0) + (self.max_practical_marks or 0) != 100:
            raise ValidationError("Theory marks + Practical marks must equal 100.")
        if self.passing_marks > 100:
            raise ValidationError("Passing marks cannot exceed 100.")

    def __str__(self):
        return f"{self.name} ({self.max_theory_marks}T + {self.max_practical_marks}P)"


class StudentExam(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending (Registered)"
        COMPLETED = "COMPLETED", "Completed"
        ABSENT = "ABSENT", "Absent"
        CANCELLED = "CANCELLED", "Cancelled"

    class FeeStatus(models.TextChoices):
        PENDING = "PENDING", "Pending (To Pay Exam Manager)"
        PAID_SEPARATELY = "PAID_SEPARATELY", "Paid to Exam Manager"
        INCLUDED_IN_MAIN = "INCLUDED_IN_MAIN", "Included in Main Fee"

    class PaymentMode(models.TextChoices):
        CASH = "CASH", "Cash"
        UPI = "UPI", "UPI"
        CARD = "CARD", "Card"
        BANK_TRANSFER = "BANK_TRANSFER", "Bank Transfer"

    student_course = models.ForeignKey(
        StudentCourse,
        on_delete=models.CASCADE,
        related_name="exams",
    )
    exam_type = models.ForeignKey(
        ExamType,
        on_delete=models.PROTECT,
        related_name="student_exams",
    )

    # Scheduling & Status
    registered_date = models.DateField(default=timezone.localdate)
    scheduled_date = models.DateField(null=True, blank=True)
    exam_date = models.DateField(null=True, blank=True, db_index=True)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PENDING, db_index=True)

    # 100-Mark Evaluation (30 Theory by Trainer + 70 Practical by Exam Manager)
    theory_marks = models.PositiveSmallIntegerField(null=True, blank=True)
    practical_marks = models.PositiveSmallIntegerField(null=True, blank=True)
    total_marks = models.PositiveSmallIntegerField(null=True, blank=True, editable=False)
    grade = models.CharField(max_length=10, blank=True, editable=False)
    is_passed = models.BooleanField(default=False, editable=False)

    theory_entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="theory_marks_entered",
    )
    evaluated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="exams_evaluated",
    )

    # Separate Exam Fee Ledger (Default ₹250)
    exam_fee = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("250.00"), validators=[MinValueValidator(0)]
    )
    exam_fee_status = models.CharField(max_length=20, choices=FeeStatus.choices, default=FeeStatus.PENDING)
    exam_fee_mode = models.CharField(max_length=20, choices=PaymentMode.choices, blank=True)
    exam_fee_paid_date = models.DateField(null=True, blank=True)
    exam_fee_receipt_no = models.CharField(max_length=30, blank=True, editable=False)
    exam_fee_collected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="exam_fees_collected",
    )

    remarks = models.CharField(max_length=255, blank=True)
    registered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="exams_registered",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-registered_date", "-created_at"]

    def clean(self):
        if self.student_course_id and not self.student_course.completion_date:
            raise ValidationError("Course completion date must be filled before taking or registering an exam.")
        if self.exam_type_id:
            if self.theory_marks is not None and self.theory_marks > self.exam_type.max_theory_marks:
                raise ValidationError(f"Theory marks cannot exceed {self.exam_type.max_theory_marks}.")
            if self.practical_marks is not None and self.practical_marks > self.exam_type.max_practical_marks:
                raise ValidationError(f"Practical marks cannot exceed {self.exam_type.max_practical_marks}.")

    def _compute_grade(self, total: int) -> tuple[str, bool]:
        if total < self.exam_type.passing_marks:
            return "FAIL", False
        if total >= 85:
            return "A+", True
        if total >= 70:
            return "A", True
        if total >= 55:
            return "B", True
        return "C", True

    def save(self, *args, **kwargs):
        # Generate receipt number when separate exam fee is marked paid
        if self.exam_fee_status == self.FeeStatus.PAID_SEPARATELY:
            if not self.exam_fee_paid_date:
                self.exam_fee_paid_date = timezone.localdate()
            if not self.exam_fee_receipt_no:
                year = timezone.localdate().year
                seq = StudentExam.objects.exclude(exam_fee_receipt_no="").count() + 1
                self.exam_fee_receipt_no = f"MCE-EXM-{year}-{seq:05d}"

        # Calculate total, grade, and pass/fail once both marks exist
        if self.theory_marks is not None and self.practical_marks is not None:
            self.total_marks = self.theory_marks + self.practical_marks
            self.grade, self.is_passed = self._compute_grade(self.total_marks)
            if self.status == self.Status.PENDING:
                self.status = self.Status.COMPLETED
            if not self.exam_date:
                self.exam_date = timezone.localdate()
        else:
            self.total_marks = None
            self.grade = ""
            self.is_passed = False

        super().save(*args, **kwargs)

    @property
    def main_fee_due(self) -> Decimal:
        return self.student_course.student.remaining_fee

    @property
    def can_generate_certificate(self) -> bool:
        return (
            self.status == self.Status.COMPLETED
            and self.is_passed
            and self.exam_type.grants_certificate
            and not hasattr(self, "certificate")
        )

    def __str__(self):
        return f"{self.student_course.student.name} - {self.student_course.course.code} ({self.exam_type.code})"


class Certificate(models.Model):
    class Status(models.TextChoices):
        GENERATED = "GENERATED", "Generated"
        PRINTED = "PRINTED", "Printed"
        HANDED_OVER = "HANDED_OVER", "Handed Over to Student"

    student_exam = models.OneToOneField(
        StudentExam,
        on_delete=models.CASCADE,
        related_name="certificate",
    )
    certificate_no = models.CharField(max_length=35, unique=True, editable=False)
    issue_date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.GENERATED)
    handover_date = models.DateField(null=True, blank=True)
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    remarks = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-issue_date", "-created_at"]

    def save(self, *args, **kwargs):
        if not self.certificate_no:
            year = timezone.localdate().year
            seq = Certificate.objects.count() + 1
            self.certificate_no = f"MCE-CERT-{year}-{seq:05d}"
        if self.status == self.Status.HANDED_OVER and not self.handover_date:
            self.handover_date = timezone.localdate()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.certificate_no} | {self.student_exam.student_course.student.name}"