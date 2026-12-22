from django.urls import path

from . import views
from .views import (
    CounsellorPerformanceReportView,
    CoursesBatchesReportView,
    FinancialSummaryView,
    OverdueFeeReportView,
    ReportsHubView,
    StudentMasterReportView,
    TrainerPerformanceReportView,
    DailyAttendanceMonitorView,
)

app_name = "reports"

urlpatterns = [
    path("", ReportsHubView.as_view(), name="hub"),
    path("finance/", FinancialSummaryView.as_view(), name="finance"),
    path("overdue/", OverdueFeeReportView.as_view(), name="overdue"),
    path("trainers/", TrainerPerformanceReportView.as_view(), name="trainers"),
    path("courses-batches/", CoursesBatchesReportView.as_view(), name="courses_batches"),
    path("counsellors/", CounsellorPerformanceReportView.as_view(), name="counsellors"),
    path("students/", StudentMasterReportView.as_view(), name="students"),
    path("attendance-monitor/", DailyAttendanceMonitorView.as_view(), name="attendance_monitor"),
    path(
    "monthly-parent-attendance/",
    views.attendance_monitor.MonthlyParentAttendanceReportView.as_view(),
    name="monthly_parent_attendance",
),
]