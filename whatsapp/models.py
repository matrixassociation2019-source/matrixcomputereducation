from django.conf import settings
from django.db import models

from students.models import Student


class RecipientType(models.TextChoices):
    STUDENT = "STUDENT", "Student"
    GUARDIAN = "GUARDIAN", "Guardian / Parent"
    ENQUIRY = "ENQUIRY", "Enquiry / Lead"
    TELECALLER = "TELECALLER", "TeleCaller"
    TRAINER = "TRAINER", "Trainer"
    COUNSELLOR = "COUNSELLOR", "Counsellor"
    BATCH_MANAGER = "BATCH_MANAGER", "Batch Manager"
    COURSE_MANAGER = "COURSE_MANAGER", "Course Manager"
    EXAM_MANAGER = "EXAM_MANAGER", "Exam Manager"
    MANAGER = "MANAGER", "Manager"
    STAFF = "STAFF", "Employee / Staff"
    CUSTOM = "CUSTOM", "Custom Number"


class WhatsAppTemplate(models.Model):
    """
    Database-driven message templates.
    Editable ONLY by Managers; selectable by allowed staff roles when sending.
    """
    class Category(models.TextChoices):
        UTILITY = "UTILITY", "Utility (₹0.115 on Meta)"
        MARKETING = "MARKETING", "Marketing (₹0.863 on Meta)"

    event_code = models.CharField(
        max_length=50,
        unique=True,
        help_text="Machine key used by MIS buttons, e.g., FEE_OVERDUE, STAFF_LATE_ALERT",
    )
    title = models.CharField(max_length=120)
    category = models.CharField(max_length=15, choices=Category.choices, default=Category.UTILITY)
    body = models.TextField(help_text="Use {placeholder} tags for dynamic fields.")
    allowed_sender_roles = models.JSONField(
        default=list,
        blank=True,
        help_text="List of RoleChoices allowed to send this template. Managers always have access.",
    )
    allowed_recipient_types = models.JSONField(
        default=list,
        blank=True,
        help_text="List of RecipientType values selectable for this template.",
    )
    default_recipient_type = models.CharField(
        max_length=20,
        choices=RecipientType.choices,
        default=RecipientType.STUDENT,
    )
    available_variables = models.JSONField(
        default=list,
        blank=True,
        help_text="Placeholder names displayed as clickable chips in the Manager editor.",
    )
    meta_template_name = models.CharField(
        max_length=120,
        blank=True,
        help_text="Meta-approved template name (e.g., fee_overdue_reminder). Required for business-initiated messages in meta_cloud_api mode.",
    )
    meta_language_code = models.CharField(
        max_length=20,
        default="en",
        blank=True,
        help_text="Meta template language code (e.g., en or en_US).",
    )
    meta_body_params = models.JSONField(
        default=list,
        blank=True,
        help_text="Ordered variable names for Meta {{1}}, {{2}}... Leave blank to auto-detect order from body.",
    )
    meta_status = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="Last synced status from Meta (APPROVED, PENDING, REJECTED, PAUSED, NOT_FOUND, LANG_MISMATCH).",
    )
    meta_category = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="Category assigned by Meta (UTILITY, MARKETING, AUTHENTICATION).",
    )
    meta_rejected_reason = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Rejection reason or language mismatch note from Meta.",
    )
    meta_status_synced_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="updated_whatsapp_templates",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title"]

    def __str__(self):
        return f"{self.title} ({self.event_code})"


class WhatsAppLog(models.Model):
    """Audit trail of every WhatsApp message dispatched or opened via wa.me."""
    class Status(models.TextChoices):
        OPENED_WAME = "OPENED_WAME", "Opened in WhatsApp (wa.me)"
        SENT = "SENT", "Sent (Cloud API)"
        DELIVERED = "DELIVERED", "Delivered (Meta)"
        READ = "READ", "Read (Meta)"
        FAILED = "FAILED", "Failed"

    template = models.ForeignKey(
        WhatsAppTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="logs",
    )
    event_code = models.CharField(max_length=50, db_index=True)
    provider = models.CharField(max_length=25, default="wa_me")
    recipient_type = models.CharField(max_length=20, choices=RecipientType.choices, default=RecipientType.STUDENT)
    recipient_name = models.CharField(max_length=120)
    recipient_phone = models.CharField(max_length=25)
    student = models.ForeignKey(
        Student,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="whatsapp_logs",
    )
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="received_whatsapp_logs",
    )
    reference_key = models.CharField(
        max_length=80,
        blank=True,
        db_index=True,
        help_text="Links log to a specific object, e.g., schedule:42 or timelog:19",
    )
    rendered_message = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPENED_WAME)
    external_message_id = models.CharField(max_length=120, blank=True, db_index=True)
    error_message = models.TextField(blank=True)

    sent_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_whatsapp_logs",
    )
    sent_at = models.DateTimeField(auto_now_add=True, db_index=True)
    status_updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-sent_at"]

    def __str__(self):
        return f"[{self.event_code}] -> {self.recipient_name} ({self.status})"


SUCCESS_LOG_STATUSES = (
    WhatsAppLog.Status.OPENED_WAME,
    WhatsAppLog.Status.SENT,
    WhatsAppLog.Status.DELIVERED,
    WhatsAppLog.Status.READ,
)