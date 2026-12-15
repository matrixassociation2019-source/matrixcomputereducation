from django.contrib import admin
from .models import Attendance, StudentHoliday, StaffShift, StaffTimeLog


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = ("date", "student_course", "status", "marked_by", "updated_at")
    list_filter = ("status", "date", "student_course__center", "student_course__batch")


@admin.register(StudentHoliday)
class StudentHolidayAdmin(admin.ModelAdmin):
    list_display = ("student", "start_date", "end_date", "reason", "created_by")

@admin.register(StaffShift)
class StaffShiftAdmin(admin.ModelAdmin):
    list_display = ("staff", "shift_label", "center", "start_time", "end_time", "is_active")
    list_filter = ("is_active", "center")

@admin.register(StaffTimeLog)
class StaffTimeLogAdmin(admin.ModelAdmin):
    list_display = ("date", "staff", "in_time", "out_time", "duration_display", "late_minutes", "status")
    list_filter = ("status", "date")