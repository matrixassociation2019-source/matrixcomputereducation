from datetime import timedelta, datetime, date as dt_date
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from centers.models import Center
from students.models import Student, StudentActivity, StudentCourse, count_working_days

class Attendance(models.Model):
    class Status(models.TextChoices):
        PRESENT = "PRESENT", "Present"
        ABSENT = "ABSENT", "Absent"
        LATE = "LATE", "Late"
        LEAVE = "LEAVE", "Leave"
        HOLIDAY = "HOLIDAY", "Holiday / Vacation"

    student_course = models.ForeignKey(
        StudentCourse,
        on_delete=models.CASCADE,
        related_name="attendance_records",
    )
    date = models.DateField(default=timezone.localdate, db_index=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PRESENT)
    remarks = models.CharField(max_length=255, blank=True)
    marked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="marked_attendances",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("student_course", "date")
        ordering = ["-date", "student_course__student__name"]

    def __str__(self):
        return f"{self.student_course.student.name} ({self.student_course.course.code}) - {self.date}: {self.status}"


class StudentHoliday(models.Model):
    """
    Marks a multi-day vacation/leave for a student from start_date to end_date.
    Automatically populates Attendance(status=HOLIDAY) for all active courses in that range.
    """
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="holidays")
    start_date = models.DateField()
    end_date = models.DateField()
    reason = models.CharField(max_length=255, blank=True, help_text="e.g., Family vacation, Exam break")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date"]

    def clean(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError("End date must be on or after start date.")

    # In attendance/models.py inside StudentHoliday:
    def apply_to_attendance(self):
        target_courses = self.student.enrollments.filter(
            status__in=[StudentCourse.Status.ACTIVE, StudentCourse.Status.ON_HOLD]
        )
        current = self.start_date
        while current <= self.end_date:
            for sc in target_courses:
                Attendance.objects.update_or_create(
                    student_course=sc,
                    date=current,
                    defaults={
                        "status": Attendance.Status.HOLIDAY,
                        "remarks": f"Holiday: {self.reason}" if self.reason else "Planned Holiday",
                        "marked_by": self.created_by,
                    },
                )
            current += timedelta(days=1)

        holiday_working_days = count_working_days(self.start_date, self.end_date)

        for sc in target_courses:
            if sc.status == StudentCourse.Status.ACTIVE:
                sc.status = StudentCourse.Status.ON_HOLD
            sc.holiday_extended_days = (sc.holiday_extended_days or 0) + holiday_working_days
            sc.save()

            StudentActivity.objects.create(
                student=self.student,
                actor=self.created_by,
                event_type=StudentActivity.EventType.STATUS_CHANGED,
                title=f"{sc.course.code} Placed On Hold (Holiday +{holiday_working_days} working days)",
                detail=(
                    f"Holiday: {self.start_date.strftime('%d %b')} to {self.end_date.strftime('%d %b %Y')} | "
                    f"New Expected End: {sc.expected_end_date.strftime('%d %b %Y') if sc.expected_end_date else 'TBD'}"
                ),
            )

    def __str__(self):
        return f"{self.student.name}: {self.start_date} to {self.end_date}"

class StaffShift(models.Model):
    """
    Planned duty schedule for staff/trainers.
    Supports Full-Day, Half-Day, and Split Shifts (multiple rows per staff member).
    """
    staff = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="shifts",
    )
    center = models.ForeignKey(
        Center,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="Leave blank if valid across all centers.",
    )
    shift_label = models.CharField(
        max_length=60,
        default="Regular Shift",
        help_text="e.g., Morning Slot, Evening Slot, Full Day",
    )
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["staff__username", "start_time"]

    def clean(self):
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError("Shift end time must be after start time.")

    def covers_batch(self, batch, center_id=None) -> bool:
        if not self.is_active:
            return False
        if center_id and self.center_id and str(self.center_id) != str(center_id):
            return False
        return self.start_time <= batch.start_time and self.end_time >= batch.end_time

    def __str__(self):
        return f"{self.staff.username} ({self.shift_label}: {self.start_time.strftime('%I:%M %p')} - {self.end_time.strftime('%I:%M %p')})"


class StaffTimeLog(models.Model):
    """
    Daily In-Time & Out-Time punch log.
    Supports multiple sessions per day for split-shift faculty (e.g., 8-12 and 4-9).
    """
    LATE_GRACE_MINUTES = 10          # 10-minute grace; only excess minutes count as late
    EARLY_PUNCH_BUFFER_MINUTES = 120 # Early check-ins up to 2h before shift map to that shift

    class Status(models.TextChoices):
        PRESENT = "PRESENT", "Present"
        HALF_DAY = "HALF_DAY", "Half Day"
        LEAVE = "LEAVE", "On Leave"
        ABSENT = "ABSENT", "Absent"

    staff = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="time_logs",
    )
    date = models.DateField(default=timezone.localdate, db_index=True)
    in_time = models.TimeField(null=True, blank=True)
    out_time = models.TimeField(null=True, blank=True)
    center = models.ForeignKey(
        Center,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PRESENT)
    late_minutes = models.PositiveIntegerField(default=0)
    remarks = models.CharField(max_length=255, blank=True)
    marked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recorded_staff_logs",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "staff__username", "in_time"]

    @classmethod
    def _match_shift_for_time(cls, log_date, punch_time, shifts):
        """
        Maps a punch-in time to its single best matching StaffShift:
        1. Active shift covering punch_time (if back-to-back/overlapping, picks latest start_time).
        2. Early check-in within EARLY_PUNCH_BUFFER_MINUTES before an upcoming shift.
        """
        if not punch_time or not shifts:
            return None

        active_matches = [s for s in shifts if s.start_time <= punch_time <= s.end_time]
        if active_matches:
            return max(active_matches, key=lambda s: s.start_time)

        punch_dt = datetime.combine(log_date, punch_time)
        early_matches = []
        for s in shifts:
            start_dt = datetime.combine(log_date, s.start_time)
            mins_before = (start_dt - punch_dt).total_seconds() / 60
            if 0 < mins_before <= cls.EARLY_PUNCH_BUFFER_MINUTES:
                early_matches.append((mins_before, s))
        if early_matches:
            early_matches.sort(key=lambda item: item[0])
            return early_matches[0][1]

        return None

    def compute_late_minutes(self) -> int:
        if not self.in_time or self.status in (self.Status.LEAVE, self.Status.ABSENT):
            return 0

        log_date = self.date or timezone.localdate()
        all_shifts = list(
            StaffShift.objects.filter(staff_id=self.staff_id, is_active=True).order_by("start_time")
        )
        if not all_shifts:
            return 0

        def _shifts_for_center(cid):
            if not cid:
                return all_shifts
            return [s for s in all_shifts if s.center_id is None or s.center_id == cid]

        matched_shift = self._match_shift_for_time(log_date, self.in_time, _shifts_for_center(self.center_id))
        if not matched_shift:
            return 0

        # Mid-shift break protection: if an earlier punch today already matched this same shift, 0m late
        earlier_logs = (
            StaffTimeLog.objects.filter(
                staff_id=self.staff_id,
                date=log_date,
                in_time__isnull=False,
                in_time__lt=self.in_time,
            )
            .exclude(status__in=[self.Status.LEAVE, self.Status.ABSENT])
        )
        if self.pk:
            earlier_logs = earlier_logs.exclude(pk=self.pk)

        for prev in earlier_logs:
            prev_shift = self._match_shift_for_time(log_date, prev.in_time, _shifts_for_center(prev.center_id))
            if prev_shift and prev_shift.pk == matched_shift.pk:
                return 0

        # Apply 10-minute grace period and count excess minutes only
        in_dt = datetime.combine(log_date, self.in_time)
        shift_start_dt = datetime.combine(log_date, matched_shift.start_time)
        raw_delay_mins = int((in_dt - shift_start_dt).total_seconds() // 60)
        return max(raw_delay_mins - self.LATE_GRACE_MINUTES, 0)

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        # Only recompute on creation or when check-in/shift-relevant fields change
        if update_fields is None or any(
            f in update_fields for f in ("in_time", "status", "center", "center_id", "date")
        ):
            self.late_minutes = self.compute_late_minutes()
            if update_fields is not None and "late_minutes" not in update_fields:
                kwargs["update_fields"] = list(update_fields) + ["late_minutes"]
        super().save(*args, **kwargs)

    @property
    def duration_minutes(self) -> int:
        if not self.in_time or not self.out_time:
            return 0
        log_date = self.date or timezone.localdate()
        in_dt = datetime.combine(log_date, self.in_time)
        out_dt = datetime.combine(log_date, self.out_time)
        diff = int((out_dt - in_dt).total_seconds() // 60)
        return max(diff, 0)

    @property
    def duration_display(self) -> str:
        mins = self.duration_minutes
        if mins <= 0:
            return "In Progress" if (self.in_time and not self.out_time) else "0m"
        hrs, rem = divmod(mins, 60)
        return f"{hrs}h {rem}m" if hrs else f"{rem}m"

    @property
    def late_display(self) -> str:
        if self.late_minutes <= 0:
            return "0m"
        hrs, rem = divmod(self.late_minutes, 60)
        return f"{hrs}h {rem}m" if hrs else f"{rem}m"

    def __str__(self):
        return f"{self.staff.username} | {self.date} ({self.in_time or '--'} - {self.out_time or 'Active'})"