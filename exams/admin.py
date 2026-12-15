from django.contrib import admin
from .models import Certificate, ExamType, StudentExam


@admin.register(ExamType)
class ExamTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "max_theory_marks", "max_practical_marks", "passing_marks", "default_exam_fee", "grants_certificate")


@admin.register(StudentExam)
class StudentExamAdmin(admin.ModelAdmin):
    list_display = ("student_course", "exam_type", "status", "theory_marks", "practical_marks", "total_marks", "grade", "exam_fee_status")
    list_filter = ("status", "exam_fee_status", "exam_type", "grade")


@admin.register(Certificate)
class CertificateAdmin(admin.ModelAdmin):
    list_display = ("certificate_no", "student_exam", "issue_date", "status", "handover_date")
    list_filter = ("status",)