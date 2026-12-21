from decimal import Decimal
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from centers.models import Center


class Employee(models.Model):
    """
    Unified HR & Staff Profile linked 1-to-1 with accounts.User.
    Roles and login permissions stay on accounts.User (via Django Groups);
    HR details, salary, center assignment, and relieving info live here.
    """
    class EmploymentType(models.TextChoices):
        FULL_TIME = "FULL_TIME", "Full-Time"
        PART_TIME = "PART_TIME", "Part-Time"
        CONTRACT = "CONTRACT", "Contract / Visiting"
        INTERN = "INTERN", "Intern"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="employee_profile",
    )
    employee_code = models.CharField(max_length=25, unique=True, editable=False)
    mobile_no = models.CharField(max_length=15, blank=True)
    alternate_phone = models.CharField(max_length=15, blank=True)
    designation = models.CharField(
        max_length=80,
        blank=True,
        help_text="e.g., Senior Python Trainer, Academic Counsellor, Center Manager",
    )
    employment_type = models.CharField(
        max_length=15,
        choices=EmploymentType.choices,
        default=EmploymentType.FULL_TIME,
    )
    primary_center = models.ForeignKey(
        Center,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="employees",
    )
    assigned_centers = models.ManyToManyField(
        Center,
        blank=True,
        related_name="assigned_employees",
        help_text="Select all centers where this employee can work or take batches.",
    )
    joining_date = models.DateField(default=timezone.localdate)
    relieving_date = models.DateField(null=True, blank=True)
    monthly_salary = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(0)],
    )
    id_proof_note = models.CharField(
        max_length=80,
        blank=True,
        help_text="Optional reference, e.g., Aadhaar last 4 digits or PAN ref",
    )
    address = models.TextField(blank=True)
    emergency_contact_name = models.CharField(max_length=100, blank=True)
    emergency_contact_phone = models.CharField(max_length=15, blank=True)
    notes = models.TextField(blank=True)

    teaching_courses = models.ManyToManyField(
        "courses.Course",
        blank=True,
        related_name="assigned_trainers",
        help_text="Courses this trainer is assigned to teach (used when Employee has the Trainer role).",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-user__is_active", "user__first_name", "user__username"]

    @property
    def full_name(self) -> str:
        return self.user.get_full_name().strip() or self.user.username

    @property
    def is_active(self) -> bool:
        return self.user.is_active

    @property
    def role_list(self) -> list[str]:
        if hasattr(self.user, "role_names"):
            return list(self.user.role_names)
        return list(self.user.groups.values_list("name", flat=True))

    @property
    def all_centers(self):
        """Returns unique list combining primary_center and all assigned_centers."""
        centers = list(self.assigned_centers.all())
        if self.primary_center and self.primary_center not in centers:
            centers.insert(0, self.primary_center)
        return centers

    def save(self, *args, **kwargs):
        if not self.employee_code:
            last = Employee.objects.order_by("-id").first()
            next_num = (last.id + 1) if last else 1
            candidate = f"MCE-EMP-{next_num:03d}"
            while Employee.objects.filter(employee_code=candidate).exists():
                next_num += 1
                candidate = f"MCE-EMP-{next_num:03d}"
            self.employee_code = candidate
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.employee_code} — {self.full_name}"


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def ensure_employee_profile(sender, instance, created, **kwargs):
    """Auto-creates an Employee HR profile whenever a new staff User is created."""
    if created:
        Employee.objects.get_or_create(user=instance)