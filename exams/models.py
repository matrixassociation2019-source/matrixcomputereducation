from decimal import Decimal
from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from centers.models import Center
from students.models import StudentCourse
from django.db.models.signals import post_save
from django.dispatch import receiver
from courses.models import Course


class ExamType(models.Model):
    """Auto-created 1-to-1 for every Course (default: 30T + 70P = 100, ₹250 fee, Grants Certificate)."""
    course = models.OneToOneField(
        Course,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="exam_type",
    )
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=20, unique=True)
    max_theory_marks = models.PositiveSmallIntegerField(default=30)
    max_practical_marks = models.PositiveSmallIntegerField(default=70)
    passing_marks = models.PositiveSmallIntegerField(default=40)
    default_exam_fee = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("250.00"), validators=[MinValueValidator(0)]
    )
    grants_certificate = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    @classmethod
    def get_for_course(cls, course: Course):
        """Returns the course's default ExamType, creating it automatically if missing."""
        exam_type, _ = cls.objects.get_or_create(
            course=course,
            defaults={
                "name": course.name[:100],
                "code": course.code[:20],
            },
        )
        return exam_type

    def clean(self):
        if (self.max_theory_marks or 0) + (self.max_practical_marks or 0) != 100:
            raise ValidationError("Theory marks + Practical marks must equal 100.")
        if self.passing_marks > 100:
            raise ValidationError("Passing marks cannot exceed 100.")

    def __str__(self):
        return f"{self.name} ({self.max_theory_marks}T + {self.max_practical_marks}P)"


@receiver(post_save, sender=Course)
def sync_course_exam_type(sender, instance, created, **kwargs):
    """Automatically creates/syncs an ExamType whenever a Course is created or renamed."""
    exam_type, was_created = ExamType.objects.get_or_create(
        course=instance,
        defaults={
            "name": instance.name[:100],
            "code": instance.code[:20],
            "is_active": instance.is_active,
        },
    )
    if not was_created:
        new_name = instance.name[:100]
        new_code = instance.code[:20]
        if exam_type.name != new_name or exam_type.code != new_code or exam_type.is_active != instance.is_active:
            exam_type.name = new_name
            exam_type.code = new_code
            exam_type.is_active = instance.is_active
            exam_type.save(update_fields=["name", "code", "is_active"])


class ExamSession(models.Model):
    """Scheduled exam slot (e.g., Saturday 6:00 PM - 9:00 PM) with one assigned trainer."""
    class Status(models.TextChoices):
        SCHEDULED = "SCHEDULED", "Scheduled (Open)"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    title = models.CharField(max_length=120, help_text="e.g., Saturday Evening Computer Exam")
    exam_date = models.DateField(db_index=True)
    start_time = models.TimeField()
    end_time = models.TimeField()
    assigned_trainer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assigned_exam_sessions",
        help_text="Trainer conducting this session (can enter marks for all registered students).",
    )
    center = models.ForeignKey(
        Center, on_delete=models.SET_NULL, null=True, blank=True, related_name="exam_sessions"
    )
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.SCHEDULED, db_index=True)
    remarks = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="exam_sessions_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-exam_date", "-start_time"]

    def clean(self):
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError("End time must be after start time.")

    def __str__(self):
        return f"{self.title} — {self.exam_date.strftime('%d %b %Y')} ({self.start_time.strftime('%I:%M %p')}–{self.end_time.strftime('%I:%M %p')})"


class StudentExam(models.Model):
    """Student registration inside an ExamSession with Practical Topic, ₹250 Fee Ledger, and 100-Mark Grading."""
    class Status(models.TextChoices):
        REGISTERED = "REGISTERED", "Registered (Pending Exam)"
        COMPLETED = "COMPLETED", "Completed"
        ABSENT = "ABSENT", "Absent"
        CANCELLED = "CANCELLED", "Cancelled"

    class FeeStatus(models.TextChoices):
        PENDING = "PENDING", "Pending (₹250 Due)"
        COLLECTED_BY_TRAINER = "COLLECTED_BY_TRAINER", "Collected by Trainer"
        INCLUDED_IN_MAIN = "INCLUDED_IN_MAIN", "Included in Main Fee"

    class PaymentMode(models.TextChoices):
        CASH = "CASH", "Cash"
        UPI = "UPI", "UPI"
        CARD = "CARD", "Card"
        BANK_TRANSFER = "BANK_TRANSFER", "Bank Transfer"

    session = models.ForeignKey(ExamSession, on_delete=models.CASCADE, related_name="student_exams")
    student_course = models.ForeignKey(StudentCourse, on_delete=models.CASCADE, related_name="exams")
    exam_type = models.ForeignKey(
        ExamType,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="student_exams",
    )
    # Assigned by trainer at registration time
    practical_topic = models.CharField(
        max_length=255,
        help_text="Practical task/project assigned to the student for this exam.",
    )

    registered_date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.REGISTERED, db_index=True)

    # Evaluation (30 Theory + 70 Practical = 100)
    theory_marks = models.PositiveSmallIntegerField(null=True, blank=True)
    practical_marks = models.PositiveSmallIntegerField(null=True, blank=True)
    total_marks = models.PositiveSmallIntegerField(null=True, blank=True, editable=False)
    grade = models.CharField(max_length=10, blank=True, editable=False)
    is_passed = models.BooleanField(default=False, editable=False)

    marks_entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="exam_marks_entered"
    )
    evaluated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="exams_evaluated"
    )

    # ₹250 Exam Fee Ledger (Collected by Trainer -> Settled with Manager)
    exam_fee = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("250.00"), validators=[MinValueValidator(0)]
    )
    exam_fee_status = models.CharField(max_length=25, choices=FeeStatus.choices, default=FeeStatus.PENDING, db_index=True)
    exam_fee_mode = models.CharField(max_length=20, choices=PaymentMode.choices, blank=True)
    fee_collected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="exam_fees_collected"
    )
    fee_collected_date = models.DateField(null=True, blank=True, db_index=True)
    fee_receipt_no = models.CharField(max_length=30, blank=True, editable=False)

    remarks = models.CharField(max_length=255, blank=True)
    registered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="exams_registered"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-session__exam_date", "student_course__student__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["session", "student_course"],
                name="unique_student_course_per_exam_session",
            )
        ]

    @property
    def main_fee_due(self) -> Decimal:
        return self.student_course.student.remaining_fee

    def clean(self):
        if self.student_course_id and not self.student_course.completion_date:
            raise ValidationError("Course completion date must be filled before registering for an exam.")
        et = self.exam_type or (ExamType.get_for_course(self.student_course.course) if self.student_course_id else None)
        if et:
            if self.theory_marks is not None and self.theory_marks > et.max_theory_marks:
                raise ValidationError(f"Theory marks cannot exceed {et.max_theory_marks}.")
            if self.practical_marks is not None and self.practical_marks > et.max_practical_marks:
                raise ValidationError(f"Practical marks cannot exceed {et.max_practical_marks}.")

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
        if self.student_course_id and not self.exam_type_id:
            self.exam_type = ExamType.get_for_course(self.student_course.course)
        # Auto-apply pre-paid main fee flag
        if self.student_course_id and self.student_course.exam_fee_included:
            self.exam_fee_status = self.FeeStatus.INCLUDED_IN_MAIN
            self.fee_collected_by = None
            self.fee_collected_date = None
            self.exam_fee_mode = ""

        # Generate receipt number when collected by trainer
        if self.exam_fee_status == self.FeeStatus.COLLECTED_BY_TRAINER:
            if not self.fee_collected_date:
                self.fee_collected_date = timezone.localdate()
            if not self.fee_receipt_no:
                year = timezone.localdate().year
                seq = StudentExam.objects.exclude(fee_receipt_no="").count() + 1
                self.fee_receipt_no = f"MCE-EXM-{year}-{seq:05d}"

        # Compute total & grade once both marks are entered
        if self.theory_marks is not None and self.practical_marks is not None:
            self.total_marks = self.theory_marks + self.practical_marks
            self.grade, self.is_passed = self._compute_grade(self.total_marks)
            if self.status == self.Status.REGISTERED:
                self.status = self.Status.COMPLETED
        else:
            self.total_marks = None
            self.grade = ""
            self.is_passed = False

        super().save(*args, **kwargs)

        # Auto-create Certificate record in the separate `certificates` app on pass
        if (
            self.status == self.Status.COMPLETED
            and self.is_passed
            and self.session.exam_type.grants_certificate
        ):
            Certificate = apps.get_model("certificates", "Certificate")
            Certificate.objects.get_or_create(student_exam=self)

        if (
                self.status == self.Status.COMPLETED
                and self.is_passed
                and self.exam_type
                and self.exam_type.grants_certificate
        ):
            Certificate = apps.get_model("certificates", "Certificate")
            Certificate.objects.get_or_create(student_exam=self)

    def __str__(self):
        return f"{self.student_course.student.name} - {self.student_course.course.code} ({self.session.exam_date})"


class TrainerFeeHandover(models.Model):
    """Records ₹250 exam fee cash/UPI handed over from a Trainer to the Manager."""
    trainer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="exam_fee_handovers"
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("1.00"))])
    handover_date = models.DateField(default=timezone.localdate, db_index=True)
    payment_mode = models.CharField(
        max_length=20, choices=StudentExam.PaymentMode.choices, default=StudentExam.PaymentMode.CASH
    )
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="exam_fee_handovers_received"
    )
    remarks = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-handover_date", "-created_at"]

    def __str__(self):
        return f"{self.trainer.username} -> ₹{self.amount} ({self.handover_date})"