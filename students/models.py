import uuid
from decimal import Decimal
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Max,Sum
from django.utils import timezone
from accounts.models import QualificationChoices, RoleChoices,AddressMixin, LeadSourceChoices
from enquiries.models import Enquiry, Institution, OnlinePlatform
from centers.models import Batch, Center
from courses.models import Course
from datetime import timedelta
from django.core.exceptions import ValidationError

class Student(AddressMixin, models.Model):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        COMPLETED = "COMPLETED", "Completed"
        ON_HOLD = "ON_HOLD", "On Hold"
        DROPPED = "DROPPED", "Dropped"

    # Core Identity
    student_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, db_index=True)
    enquiry = models.OneToOneField(
        Enquiry,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="converted_student",
        help_text="Linked automatically when converted from an Enquiry; blank for direct admissions.",
    )
    photo = models.ImageField(upload_to="students/photos/%Y/%m/", null=True, blank=True)
    name = models.CharField(max_length=150)
    mobile_no = models.CharField(max_length=15, db_index=True)
    alt_mobile_no = models.CharField(max_length=15, blank=True)
    email = models.EmailField(blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    qualification = models.CharField(
        max_length=120,
        choices=QualificationChoices.choices,
        blank=True,
        default="",
    )
    receipt_no = models.CharField(
        max_length=50,
        blank=True,
        default="",
        db_index=True,
        help_text="Manual admission receipt number entered by counsellor.",
    )

    # Guardian Details
    guardian_name = models.CharField(max_length=150, blank=True)
    guardian_mobile = models.CharField(max_length=15, blank=True)

    # Admission & Ownership
    counsellor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="admitted_students",
        limit_choices_to={"groups__name": RoleChoices.COUNSELLOR},
    )
    joining_date = models.DateField(default=timezone.localdate)
    # Source & Attribution Tracking (matches Enquiry)
    lead_source = models.CharField(
        max_length=25,
        choices=LeadSourceChoices.choices,
        blank=True,
        default="",
        help_text="How the student found the institute.",
    )
    online_platform = models.ForeignKey(
        OnlinePlatform,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="students",
    )
    institution = models.ForeignKey(
        Institution,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="students",
    )
    referred_by_trainer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="trainer_referred_students",
        limit_choices_to={"groups__name": RoleChoices.TRAINER},
    )
    referred_by_student_name = models.CharField(max_length=150, blank=True, default="")
    referred_by_student_id = models.CharField(max_length=50, blank=True, default="", help_text="Optional Student ID")
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.ACTIVE)

    # Combined Fee Ledger & Dual Discounts
    official_fee = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)]
    )
    discount_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Percentage discount (0–100%).",
    )
    discount_cash = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(0)],
        help_text="Flat cash discount in INR.",
    )
    final_fee = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)]
    )
    paid_fee = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)]
    )
    is_fee_locked = models.BooleanField(
        default=True,
        help_text="Locked after initial admission. Counsellors must submit a FeeChangeRequest to edit.",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-joining_date", "-created_at"]

    def calculate_final_fee(self) -> Decimal:
        pct_deduction = (self.official_fee * self.discount_percent) / Decimal("100.00")
        net = self.official_fee - pct_deduction - self.discount_cash
        return max(net.quantize(Decimal("0.01")), Decimal("0.00"))

    def save(self, *args, **kwargs):
        self.final_fee = self.calculate_final_fee()
        self.sync_composed_address()
        super().save(*args, **kwargs)

    def sync_paid_fee(self):
        total_paid = self.installments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        self.paid_fee = total_paid
        self.save(update_fields=["paid_fee", "updated_at"])

    @property
    def remaining_fee(self) -> Decimal:
        return max(self.final_fee - self.paid_fee, Decimal("0.00"))

    @property
    def short_id(self) -> str:
        return str(self.student_id).split("-")[0].upper()

    @property
    def source_detail_display(self) -> str:
        if not self.lead_source:
            return ""
        if self.lead_source == LeadSourceChoices.INTERNET and self.online_platform:
            return f"Internet: {self.online_platform.name}"
        if self.lead_source == LeadSourceChoices.SEMINAR and self.institution:
            return f"Seminar: {self.institution.name}"
        if self.lead_source == LeadSourceChoices.TRAINER_REFERRAL and self.referred_by_trainer:
            return f"Trainer Ref: {self.referred_by_trainer.get_full_name() or self.referred_by_trainer.username}"
        if self.lead_source == LeadSourceChoices.STUDENT_REFERRAL and self.referred_by_student_name:
            sid = f" ({self.referred_by_student_id})" if self.referred_by_student_id else ""
            return f"Student Ref: {self.referred_by_student_name}{sid}"
        return self.get_lead_source_display()
    def __str__(self):
        return f"{self.name} ({self.short_id})"

class StudentCourse(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending (Not Started)"
        ACTIVE = "ACTIVE", "Ongoing"
        ON_HOLD = "ON_HOLD", "On Hold (Holiday / Paused)"
        COMPLETED = "COMPLETED", "Completed"
        DROPPED = "DROPPED", "Dropped"

    student = models.ForeignKey("Student", on_delete=models.CASCADE, related_name="enrollments")
    course = models.ForeignKey("courses.Course", on_delete=models.PROTECT, related_name="student_enrollments")
    center = models.ForeignKey("centers.Center", on_delete=models.PROTECT, null=True, blank=True, related_name="student_enrollments")
    batch = models.ForeignKey("centers.Batch", on_delete=models.PROTECT, null=True, blank=True, related_name="student_enrollments")
    trainer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_student_courses",
    )

    status = models.CharField(max_length=15, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    start_date = models.DateField(null=True, blank=True)

    # Working-day duration & extensions (excluding Sundays)
    duration_days = models.PositiveIntegerField(default=45, help_text="Base working days copied from Course")
    holiday_extended_days = models.PositiveIntegerField(default=0, help_text="Working days auto-added from StudentHoliday")
    approved_extended_days = models.PositiveIntegerField(default=0, help_text="Extra working days approved by Course Manager/Manager")
    expected_end_date = models.DateField(null=True, blank=True, db_index=True)
    completion_date = models.DateField(null=True, blank=True)

    exam_fee_included = models.BooleanField(
        default=False,
        help_text="Check if the ₹250 exam fee is already included in the main course fee.",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def clean(self):
        if self.status == self.Status.ACTIVE:
            if not self.center_id or not self.batch_id or not self.start_date:
                raise ValidationError("Ongoing courses require a Center, Batch, and Start Date. Set status to Pending if starting later.")

    @property
    def total_working_days(self) -> int:
        return (self.duration_days or 0) + (self.holiday_extended_days or 0) + (self.approved_extended_days or 0)

    @property
    def is_overdue(self) -> bool:
        if self.status != self.Status.ACTIVE or not self.expected_end_date or self.completion_date:
            return False
        return timezone.localdate() > self.expected_end_date

    @property
    def working_days_delta(self):
        """
        Positive = working days remaining until expected_end_date.
        Negative = working days overdue past expected_end_date.
        """
        if not self.expected_end_date:
            return None
        today = timezone.localdate()
        if today <= self.expected_end_date:
            return count_working_days(today, self.expected_end_date) - 1
        return -(count_working_days(self.expected_end_date, today) - 1)

    def save(self, *args, **kwargs):
        # Copy base duration from Course on initial creation if not explicitly overridden
        if not self.pk and self.course_id and self.duration_days == 45:
            self.duration_days = self.course.duration_days

        if self.start_date:
            self.expected_end_date = add_working_days(self.start_date, self.total_working_days)
        else:
            self.expected_end_date = None

        if self.status == self.Status.COMPLETED and not self.completion_date:
            self.completion_date = timezone.localdate()

        super().save(*args, **kwargs)

        if self.exam_fee_included:
            self.exams.filter(exam_fee_status="PENDING").update(
                exam_fee_status="INCLUDED_IN_MAIN"
            )

    def __str__(self):
        return f"{self.student.name} - {self.course.code} ({self.get_status_display()})"


class CourseExtensionRequest(models.Model):
    """Manual duration extension request reviewed exclusively by Course Manager & Manager."""
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending Approval"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    student_course = models.ForeignKey(StudentCourse, on_delete=models.CASCADE, related_name="extension_requests")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="course_extensions_requested")
    extra_days = models.PositiveIntegerField(help_text="Extra working days requested (excluding Sundays)")
    reason = models.TextField()

    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="course_extensions_reviewed",
    )
    manager_remarks = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.student_course} (+{self.extra_days} working days)"

class BatchTransferRequest(models.Model):
    """Center / Batch transfer request requiring Manager approval."""
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending Approval"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    student_course = models.ForeignKey(
        StudentCourse, on_delete=models.CASCADE, related_name="transfer_requests"
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="batch_transfers_requested",
    )

    # Snapshot of assignment at request time
    from_center = models.ForeignKey(
        "centers.Center", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    from_batch = models.ForeignKey(
        "centers.Batch", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    from_trainer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    # Requested destination
    to_center = models.ForeignKey(
        "centers.Center", on_delete=models.PROTECT, related_name="incoming_batch_transfers"
    )
    to_batch = models.ForeignKey(
        "centers.Batch", on_delete=models.PROTECT, related_name="incoming_batch_transfers"
    )
    to_trainer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="incoming_trainer_transfers",
    )
    reason = models.TextField()

    status = models.CharField(
        max_length=15, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="batch_transfers_reviewed",
    )
    manager_remarks = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        old_b = self.from_batch.name if self.from_batch else "Unassigned"
        return f"{self.student_course} ({old_b} -> {self.to_batch.name})"

class Installment(models.Model):
    """Actual fee payment received. Generates a unique receipt number."""
    class PaymentMode(models.TextChoices):
        CASH = "CASH", "Cash"
        UPI = "UPI", "UPI"
        CARD = "CARD", "Card"
        BANK_TRANSFER = "BANK_TRANSFER", "Bank Transfer"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="installments")
    receipt_no = models.CharField(max_length=30, unique=True, editable=False)
    installment_no = models.PositiveSmallIntegerField(editable=False)
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    payment_date = models.DateField(default=timezone.localdate)
    payment_mode = models.CharField(max_length=20, choices=PaymentMode.choices, default=PaymentMode.CASH)
    remarks = models.CharField(max_length=255, blank=True)
    collected_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["installment_no"]

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        if is_new:
            last_no = self.student.installments.aggregate(m=Max("installment_no"))["m"] or 0
            self.installment_no = last_no + 1
            year = timezone.localdate().year
            prefix = f"MCE-{year}-"
            last_receipt = (
                Installment.objects.filter(receipt_no__startswith=prefix)
                .order_by("-receipt_no")
                .values_list("receipt_no", flat=True)
                .first()
            )
            next_seq = int(last_receipt.split("-")[-1]) + 1 if last_receipt else 1
            self.receipt_no = f"{prefix}{next_seq:05d}"
        super().save(*args, **kwargs)
        self.student.sync_paid_fee()

    def __str__(self):
        return f"{self.receipt_no} | {self.student.name} (₹{self.amount})"


class InstallmentSchedule(models.Model):
    """Future planned installment due dates entered during admission."""
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PAID = "PAID", "Paid"
        OVERDUE = "OVERDUE", "Overdue"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="installment_schedules")
    schedule_no = models.PositiveSmallIntegerField(default=1)
    due_date = models.DateField()
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    remarks = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PENDING)

    class Meta:
        ordering = ["due_date", "schedule_no"]

    @property
    def is_overdue(self) -> bool:
        return self.status == self.Status.PENDING and self.due_date < timezone.localdate()

    def __str__(self):
        return f"{self.student.name} - Due {self.due_date} (₹{self.amount})"


class StudentActivity(models.Model):
    """Automatic audit log for batch changes, trainer changes, fee edits, and payments."""
    class EventType(models.TextChoices):
        ADMISSION = "ADMISSION", "Admission"
        COURSE_ADDED = "COURSE_ADDED", "Course Added"
        BATCH_CHANGED = "BATCH_CHANGED", "Batch Changed"
        TRAINER_CHANGED = "TRAINER_CHANGED", "Trainer Changed"
        FEE_PAID = "FEE_PAID", "Fee Paid"
        FEE_CHANGED = "FEE_CHANGED", "Fee Changed (Manager Approved)"
        STATUS_CHANGED = "STATUS_CHANGED", "Status Changed"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="activities")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    event_type = models.CharField(max_length=20, choices=EventType.choices)
    title = models.CharField(max_length=150)
    detail = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "Student Activities"
        ordering = ["-created_at"]

    def __str__(self):
        return f"[{self.event_type}] {self.student.name} - {self.title}"

def count_working_days(start_date, end_date) -> int:
    """Counts Monday–Saturday days between start_date and end_date inclusive (skips Sundays)."""
    if not start_date or not end_date or end_date < start_date:
        return 0
    total = 0
    curr = start_date
    while curr <= end_date:
        if curr.weekday() != 6:  # 6 = Sunday
            total += 1
        curr += timedelta(days=1)
    return total


def add_working_days(start_date, working_days: int):
    """
    Returns the target completion date after counting `working_days` (Monday–Saturday).
    Skips all Sundays.
    """
    if not start_date:
        return None
    curr = start_date
    while curr.weekday() == 6:
        curr += timedelta(days=1)

    if working_days <= 1:
        return curr

    remaining = working_days - 1
    while remaining > 0:
        curr += timedelta(days=1)
        if curr.weekday() != 6:
            remaining -= 1
    return curr