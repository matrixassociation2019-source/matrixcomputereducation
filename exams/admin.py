# exams/admin.py
from django.contrib import admin
from .models import ExamSession, ExamType, StudentExam, TrainerFeeHandover


@admin.register(ExamType)
class ExamTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "max_theory_marks", "max_practical_marks", "passing_marks", "default_exam_fee")


@admin.register(ExamSession)
class ExamSessionAdmin(admin.ModelAdmin):
    list_display = ("title", "exam_date", "start_time", "end_time", "assigned_trainer", "status")
    list_filter = ("status", "exam_date", "assigned_trainer")


@admin.register(StudentExam)
class StudentExamAdmin(admin.ModelAdmin):
    list_display = ("student_course","exam_type", "session", "status", "theory_marks", "practical_marks", "total_marks", "grade", "exam_fee_status", "fee_collected_by")
    list_filter = ("status", "exam_fee_status", "session")


@admin.register(TrainerFeeHandover)
class TrainerFeeHandoverAdmin(admin.ModelAdmin):
    list_display = ("trainer", "amount", "handover_date", "payment_mode", "received_by")
    list_filter = ("trainer", "payment_mode")