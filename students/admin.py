from django.contrib import admin
from .models import Installment, InstallmentSchedule, Student, StudentActivity, StudentCourse


class StudentCourseInline(admin.TabularInline):
    model = StudentCourse
    extra = 1


class InstallmentInline(admin.TabularInline):
    model = Installment
    extra = 0
    readonly_fields = ("receipt_no", "installment_no", "collected_by", "created_at")


class InstallmentScheduleInline(admin.TabularInline):
    model = InstallmentSchedule
    extra = 1


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    inlines = [StudentCourseInline, InstallmentInline, InstallmentScheduleInline]
    list_display = ("short_id", "name", "mobile_no", "counsellor", "final_fee", "paid_fee", "remaining_fee", "status")
    list_filter = ("status", "counsellor", "joining_date")
    search_fields = ("name", "mobile_no", "student_id")
    readonly_fields = ("student_id", "final_fee", "paid_fee")


@admin.register(StudentActivity)
class StudentActivityAdmin(admin.ModelAdmin):
    list_display = ("student", "event_type", "title", "actor", "created_at")
    list_filter = ("event_type",)