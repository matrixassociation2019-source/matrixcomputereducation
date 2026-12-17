from .academics import CoursesBatchesReportView
from .attendance_monitor import DailyAttendanceMonitorView
from .counsellors import CounsellorPerformanceReportView
from .finance import FinancialSummaryView, OverdueFeeReportView
from .hub import ReportsHubView
from .students import StudentMasterReportView
from .trainers import TrainerPerformanceReportView

__all__ = [
    "ReportsHubView",
    "FinancialSummaryView",
    "OverdueFeeReportView",
    "TrainerPerformanceReportView",
    "CoursesBatchesReportView",
    "CounsellorPerformanceReportView",
    "StudentMasterReportView",
    "DailyAttendanceMonitorView",
]