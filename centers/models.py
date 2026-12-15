from datetime import datetime, date
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from accounts.models import RoleChoices


class BatchCategory(models.Model):
    """
    Dynamic departments/streams: Computer, English, Commerce, etc.
    """
    name = models.CharField(max_length=100, unique=True)
    resource_label = models.CharField(
        max_length=50,
        default="Seats",
        help_text="Unit name for capacity (e.g., 'PCs' for Computer, 'Seats' for English/Commerce).",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "Batch Categories"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Center(models.Model):
    name = models.CharField(max_length=150, unique=True)
    address = models.TextField(blank=True)
    contact_no = models.CharField(max_length=20, blank=True)
    open_time = models.TimeField()
    close_time = models.TimeField()
    present_counsellors = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="present_at_centers",
        limit_choices_to={"groups__name": RoleChoices.COUNSELLOR},
        help_text="Counsellors currently seated/on duty at this center.",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def clean(self):
        if self.open_time and self.close_time and self.close_time <= self.open_time:
            raise ValidationError("Close time must be later than open time.")

    def __str__(self):
        return self.name


class CenterCapacity(models.Model):
    """
    Tracks total, repair, and working PCs/Seats per Center and Category.
    """
    center = models.ForeignKey(
        Center,
        on_delete=models.CASCADE,
        related_name="capacities",
    )
    category = models.ForeignKey(
        BatchCategory,
        on_delete=models.PROTECT,
        related_name="center_capacities",
    )
    total_units = models.PositiveIntegerField(default=0)
    repair_units = models.PositiveIntegerField(
        default=0,
        help_text="PCs under repair or unusable seats.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Center Capacities"
        unique_together = ("center", "category")
        ordering = ["center__name", "category__name"]

    def clean(self):
        if self.repair_units > self.total_units:
            raise ValidationError("Repair units cannot exceed total units.")

    @property
    def working_units(self) -> int:
        return max(self.total_units - self.repair_units, 0)

    def __str__(self):
        return f"{self.center.name} - {self.category.name}: {self.working_units} {self.category.resource_label}"


class Batch(models.Model):
    """
    Supports both:
    - Global Time Slots (center=None) shared across all centers
    - Center-Specific Batches (center=<Center>)
    Duration is flexible (1 hr, 1.5 hrs, 2 hrs, etc.).
    """
    center = models.ForeignKey(
        Center,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="batches",
        help_text="Leave blank to make this a Global Time Slot available across all centers.",
    )
    category = models.ForeignKey(
        BatchCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="batches",
        help_text="Optional for global slots; select Computer/English/Commerce for stream-specific batches.",
    )
    name = models.CharField(max_length=120)
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "Batches"
        ordering = ["start_time", "end_time", "name"]

    def clean(self):
        if self.start_time and self.end_time:
            if self.end_time <= self.start_time:
                raise ValidationError("End time must be after start time.")

            if self.center:
                if self.start_time < self.center.open_time or self.end_time > self.center.close_time:
                    raise ValidationError(
                        f"Batch time must fall within {self.center.name}'s hours "
                        f"({self.center.open_time.strftime('%I:%M %p')} - {self.center.close_time.strftime('%I:%M %p')})."
                    )

    @property
    def is_global(self) -> bool:
        return self.center is None

    @property
    def duration_minutes(self) -> int:
        dt_start = datetime.combine(date.today(), self.start_time)
        dt_end = datetime.combine(date.today(), self.end_time)
        return int((dt_end - dt_start).total_seconds() // 60)

    @property
    def duration_display(self) -> str:
        mins = self.duration_minutes
        hours, rem = divmod(mins, 60)
        if hours and rem:
            return f"{hours} hr {rem} min"
        if hours:
            return f"{hours} hr" if hours == 1 else f"{hours} hrs"
        return f"{rem} min"

    def __str__(self):
        scope = self.center.name if self.center else "Global"
        cat = f" [{self.category.name}]" if self.category else ""
        return f"{self.name} ({self.start_time.strftime('%I:%M %p')} - {self.end_time.strftime('%I:%M %p')}) - {scope}{cat}"