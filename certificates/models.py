from django.conf import settings
from django.db import models
from django.utils import timezone
from exams.models import StudentExam


class Certificate(models.Model):
    """
    Post-exam certificate lifecycle:
    NOT_CREATED -> CREATED (Graphic) -> PRINTED (In Classroom) -> GIVEN (Handed to Student).
    Auto-created when a student passes a certificate-eligible StudentExam.
    """
    class Status(models.TextChoices):
        NOT_CREATED = "NOT_CREATED", "Pending Creation"
        CREATED = "CREATED", "Created (Graphic)"
        PRINTED = "PRINTED", "Printed (In Classroom)"
        GIVEN = "GIVEN", "Given to Student"

    student_exam = models.OneToOneField(
        StudentExam,
        on_delete=models.CASCADE,
        related_name="certificate",
    )
    certificate_no = models.CharField(max_length=35, unique=True, editable=False)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.NOT_CREATED, db_index=True)

    created_in_graphic_date = models.DateField(null=True, blank=True)
    printed_date = models.DateField(null=True, blank=True)
    given_date = models.DateField(null=True, blank=True)

    given_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="certificates_given"
    )
    collected_by_note = models.CharField(max_length=120, blank=True, help_text="e.g., Self, Mother, Brother")
    remarks = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-student_exam__session__exam_date", "student_exam__student_course__student__name"]

    @property
    def issue_date(self):
        return self.created_in_graphic_date or self.student_exam.session.exam_date

    def save(self, *args, **kwargs):
        if not self.certificate_no:
            year = timezone.localdate().year
            seq = Certificate.objects.count() + 1
            self.certificate_no = f"MCE-CERT-{year}-{seq:05d}"

        today = timezone.localdate()
        if self.status == self.Status.CREATED and not self.created_in_graphic_date:
            self.created_in_graphic_date = today
        elif self.status == self.Status.PRINTED:
            if not self.created_in_graphic_date:
                self.created_in_graphic_date = today
            if not self.printed_date:
                self.printed_date = today
        elif self.status == self.Status.GIVEN:
            if not self.created_in_graphic_date:
                self.created_in_graphic_date = today
            if not self.printed_date:
                self.printed_date = today
            if not self.given_date:
                self.given_date = today

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.certificate_no} | {self.student_exam.student_course.student.name} ({self.get_status_display()})"
