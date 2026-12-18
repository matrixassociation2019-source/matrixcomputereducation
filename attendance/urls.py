from django.urls import path
from . import views

app_name = "attendance"

urlpatterns = [
    path("", views.RollCallView.as_view(), name="roll_call"),
    path("holidays/", views.StudentHolidayCreateView.as_view(), name="holiday_create"),
    path("unmarked/", views.UnmarkedAttendanceReportView.as_view(), name="unmarked_report"),
    path("staff/punch/", views.StaffSelfPunchView.as_view(), name="staff_punch"),
    path("staff/", views.StaffAttendanceRegisterView.as_view(), name="staff_register"),
    path("staff/shifts/", views.StaffShiftManageView.as_view(), name="staff_shifts"),
    path("staff/shifts/<int:pk>/delete/", views.StaffShiftDeleteView.as_view(), name="staff_shift_delete"),
    path("quick-mark/", views.QuickMarkAttendanceView.as_view(), name="quick_mark"),
]