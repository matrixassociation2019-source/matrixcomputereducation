import re
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from accounts.models import AddressMixin, QualificationChoices, RoleChoices
from centers.models import Batch, Center
from courses.models import Course

def normalize_mobile(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) < 10:
        raise ValidationError("Enter a valid 10-digit mobile number.")
    return digits[-10:]

class Institution(models.Model):
    """Schools and Colleges where Matrix Computer Education conducts seminars."""
    class Type(models.TextChoices):
        SCHOOL = "SCHOOL", "School"
        JUNIOR_COLLEGE = "JUNIOR_COLLEGE", "Junior College"
        DEGREE_COLLEGE = "DEGREE_COLLEGE", "Degree College"
        CLASSES = "CLASSES" , "Classes"
        OTHER = "OTHER", "Other"

    name = models.CharField(max_length=200, unique=True)
    institution_type = models.CharField(max_length=20, choices=Type.choices, default=Type.SCHOOL)
    address = models.TextField(blank=True)
    area = models.CharField(max_length=100, blank=True, help_text="e.g., Dahisar East, Borivali, Virar")
    contact_person = models.CharField(max_length=120, blank=True, help_text="Principal / Coordinator / TPO")
    contact_no = models.CharField(max_length=20, blank=True)
    last_seminar_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.get_institution_type_display()})"


class OnlinePlatform(models.Model):
    """Internet / Social Media channels (Instagram, Facebook, Google, YouTube, etc.)."""
    name = models.CharField(max_length=80, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Enquiry(AddressMixin,models.Model):
    class Status(models.TextChoices):
        NEW = "NEW", "New"
        CALLING = "CALLING", "Calling"
        FOLLOW_UP = "FOLLOW_UP", "Follow-Up Scheduled"
        VISIT_SCHEDULED = "VISIT_SCHEDULED", "Center Visit Scheduled"
        CONVERTED = "CONVERTED", "Converted to Student"
        NOT_INTERESTED = "NOT_INTERESTED", "Not Interested"

    class Probability(models.TextChoices):
        HIGH = "HIGH", "High"
        MEDIUM = "MEDIUM", "Medium"
        LOW = "LOW", "Low"

    class Source(models.TextChoices):
        WALK_IN = "WALK_IN", "Walk-in"
        CALLING_LEAD = "CALLING_LEAD", "Calling Lead (Telecalling)"
        INTERNET = "INTERNET", "Internet / Social Media"
        SEMINAR = "SEMINAR", "School / College Seminar"
        TRAINER_REFERRAL = "TRAINER_REFERRAL", "Trainer Referral"
        STUDENT_REFERRAL = "STUDENT_REFERRAL", "Student Referral"
        OTHER = "OTHER", "Other"

    # Student / Lead Info
    name = models.CharField(max_length=150)
    mobile_no = models.CharField(max_length=15, unique=True, db_index=True)
    alt_mobile_no = models.CharField(max_length=15, blank=True)
    email = models.EmailField(blank=True)
    qualification = models.CharField(
        max_length=120,
        choices=QualificationChoices.choices,
        blank=True,
        default="",
    )
    # Strict 1-to-1 Staff Ownership
    assigned_counsellor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="counsellor_enquiries",
        limit_choices_to={"groups__name": RoleChoices.COUNSELLOR},
    )
    assigned_telecaller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="telecaller_enquiries",
        limit_choices_to={"groups__name": RoleChoices.TELECALLER},
    )

    # Academic & Center Preferences
    interested_courses = models.ManyToManyField(Course, blank=True, related_name="enquiries")
    preferred_center = models.ForeignKey(Center, on_delete=models.SET_NULL, null=True, blank=True, related_name="enquiries")
    preferred_batch = models.ForeignKey(Batch, on_delete=models.SET_NULL, null=True, blank=True, related_name="enquiries")

    # Source & Attribution Tracking
    source = models.CharField(max_length=20, choices=Source.choices, default=Source.WALK_IN)
    online_platform = models.ForeignKey(
        OnlinePlatform, on_delete=models.SET_NULL, null=True, blank=True, related_name="enquiries"
    )
    institution = models.ForeignKey(
        Institution, on_delete=models.SET_NULL, null=True, blank=True, related_name="enquiries"
    )
    referred_by_trainer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="trainer_referred_enquiries",
        limit_choices_to={"groups__name": RoleChoices.TRAINER},
    )
    # Upgraded to FK("students.Student") once the students app is built
    referred_by_student_name = models.CharField(max_length=150, blank=True)
    referred_by_student_id = models.CharField(max_length=50, blank=True, help_text="Optional Student ID")

    # Pipeline & Follow-Up Tracking
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    admission_probability = models.CharField(max_length=10, choices=Probability.choices, default=Probability.MEDIUM)
    next_followup_at = models.DateTimeField(null=True, blank=True, db_index=True)
    followup_reminder_sent = models.BooleanField(default=False)
    notes = models.TextField(blank=True)

    # Audit
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="created_enquiries"
    )
    enquiry_date = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Enquiries"
        ordering = ["-enquiry_date"]

    def save(self, *args, **kwargs):
        self.mobile_no = normalize_mobile(self.mobile_no)
        self.sync_composed_address()
        super().save(*args, **kwargs)

    @property
    def source_detail_display(self) -> str:
        if self.source == self.Source.INTERNET and self.online_platform:
            return f"Internet: {self.online_platform.name}"
        if self.source == self.Source.SEMINAR and self.institution:
            return f"Seminar: {self.institution.name}"
        if self.source == self.Source.TRAINER_REFERRAL and self.referred_by_trainer:
            return f"Trainer Ref: {self.referred_by_trainer.get_full_name() or self.referred_by_trainer.username}"
        if self.source == self.Source.STUDENT_REFERRAL and self.referred_by_student_name:
            sid = f" ({self.referred_by_student_id})" if self.referred_by_student_id else ""
            return f"Student Ref: {self.referred_by_student_name}{sid}"
        return self.get_source_display()

    def __str__(self):
        return f"{self.name} ({self.mobile_no}) - {self.get_status_display()}"


class FollowUpLog(models.Model):
    class CallOutcome(models.TextChoices):
        ANSWERED = "ANSWERED", "Answered"
        NO_ANSWER = "NO_ANSWER", "No Answer"
        BUSY = "BUSY", "Busy"
        SWITCHED_OFF = "SWITCHED_OFF", "Switched Off"
        CALLBACK = "CALLBACK", "Callback Requested"
        VISIT_CONFIRMED = "VISIT_CONFIRMED", "Visit Confirmed"
        NOT_INTERESTED = "NOT_INTERESTED", "Not Interested"

    enquiry = models.ForeignKey(Enquiry, on_delete=models.CASCADE, related_name="followup_logs")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    call_outcome = models.CharField(max_length=20, choices=CallOutcome.choices)
    remarks = models.TextField(blank=True)
    next_followup_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_followup = models.BooleanField(
        default=False,
        help_text="Auto-marked True if this enquiry was already called previously.",
    )

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.pk:
            # If the enquiry already has at least one previous call log, this is a follow-up
            self.is_followup = FollowUpLog.objects.filter(enquiry=self.enquiry).exists()
        super().save(*args, **kwargs)
        # Sync next follow-up time & reset reminder flag on the parent Enquiry
        update_fields = ["updated_at"]
        if self.next_followup_at:
            self.enquiry.next_followup_at = self.next_followup_at
            self.enquiry.followup_reminder_sent = False
            if self.enquiry.status == Enquiry.Status.NEW:
                self.enquiry.status = Enquiry.Status.FOLLOW_UP
            update_fields.extend(["next_followup_at", "followup_reminder_sent", "status"])
        elif self.call_outcome == self.CallOutcome.NOT_INTERESTED:
            self.enquiry.status = Enquiry.Status.NOT_INTERESTED
            self.enquiry.next_followup_at = None
            update_fields.extend(["status", "next_followup_at"])
        self.enquiry.save(update_fields=update_fields)

    def __str__(self):
        return f"{self.enquiry.name} - {self.get_call_outcome_display()}"


class LeadImportBatch(models.Model):
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    assigned_counsellor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="import_batches_counsellor",
    )
    assigned_telecaller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="import_batches_telecaller",
    )
    total_rows = models.PositiveIntegerField(default=0)
    imported_count = models.PositiveIntegerField(default=0)
    duplicate_skipped_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Import #{self.pk}: {self.imported_count}/{self.total_rows} imported"