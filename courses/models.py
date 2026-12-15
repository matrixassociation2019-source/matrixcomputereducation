from django.core.validators import MinValueValidator
from django.db import models
from centers.models import BatchCategory


class Course(models.Model):
    category = models.ForeignKey(
        BatchCategory,
        on_delete=models.PROTECT,
        related_name="courses",
        help_text="Stream/Department (e.g., Computer, English, Commerce).",
    )
    code = models.CharField(
        max_length=20,
        unique=True,
        help_text="Short unique code for receipts & certificates (e.g., PY-01, ENG-SPK).",
    )
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True, help_text="Syllabus overview or key topics.")
    duration_months = models.PositiveSmallIntegerField(
        default=3,
        validators=[MinValueValidator(1)],
        help_text="Standard course duration in months.",
    )
    course_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
        help_text="Official base fee in INR.",
    )
    has_exam = models.BooleanField(
        default=True,
        help_text="Check if this course requires an exam and certificate.",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    duration_days = models.PositiveIntegerField(
        default=45,
        help_text="Standard course duration in working days (excluding Sundays).",
    )

    class Meta:
        ordering = ["category__name", "name"]

    def save(self, *args, **kwargs):
        if self.code:
            self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    @property
    def duration_display(self) -> str:
        return f"{self.duration_months} month" if self.duration_months == 1 else f"{self.duration_months} months"

    def __str__(self):
        return f"[{self.code}] {self.name} (₹{self.course_fee})"
