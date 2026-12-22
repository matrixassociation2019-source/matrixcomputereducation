from django.urls import path
from . import views
from django.views.generic import RedirectView

app_name = "students"

urlpatterns = [
    path("", views.StudentListView.as_view(), name="student_list"),
    path("admit/", views.StudentAdmissionView.as_view(), name="student_admit"),
    path("convert/<int:enquiry_pk>/", views.StudentAdmissionView.as_view(), name="convert_enquiry"),
    path("<int:pk>/", views.StudentDetailView.as_view(), name="student_detail"),
    path("<int:pk>/delete/", views.StudentDeleteView.as_view(), name="student_delete"),

    path("<int:pk>/add-installment/", views.AddInstallmentView.as_view(), name="add_installment"),
    path("receipt/<int:pk>/", views.InstallmentReceiptView.as_view(), name="receipt"),

    path("enrollment/<int:pk>/edit/", views.StudentCourseUpdateView.as_view(), name="enrollment_update"),

    path("<int:pk>/fee-change-request/", views.SubmitFeeChangeRequestView.as_view(), name="submit_fee_request"),
    path("fee-requests/", views.FeeChangeRequestListView.as_view(), name="fee_change_list"),
    path("fee-requests/<int:pk>/review/", views.FeeChangeRequestReviewView.as_view(), name="review_fee_request"),
    path("<int:pk>/edit/", views.StudentManagerUpdateView.as_view(), name="student_update"),
    path("<int:pk>/edit-profile/", views.StudentProfileUpdateView.as_view(), name="student_profile_update"),

    path("course-tracker/", views.CourseProgressTrackerView.as_view(), name="course_tracker"),
    path("enrollment/<int:pk>/start/", views.StartPendingCourseView.as_view(), name="start_course"),
    path("enrollment/<int:pk>/resume/", views.ResumeCourseView.as_view(), name="resume_course"),
    path("enrollment/<int:pk>/request-extension/", views.SubmitCourseExtensionView.as_view(), name="request_extension"),
    path("extension-requests/", views.CourseExtensionListView.as_view(), name="extension_list"),
    path("extension-requests/<int:pk>/review/", views.CourseExtensionReviewView.as_view(), name="review_extension"),

    path("reports/finance/", RedirectView.as_view(pattern_name="reports:finance", query_string=True), name="report_finance"),
    path("reports/overdue/", RedirectView.as_view(pattern_name="reports:overdue", query_string=True), name="report_overdue"),
    path("api/available-trainers/", views.AvailableTrainersAPIView.as_view(), name="api_available_trainers"),

    path("enrollment/<int:pk>/request-transfer/", views.SubmitBatchTransferView.as_view(), name="request_batch_transfer"),
    path("batch-transfers/", views.BatchTransferListView.as_view(), name="batch_transfer_list"),
    path("batch-transfers/<int:pk>/review/", views.BatchTransferReviewView.as_view(), name="review_batch_transfer"),
    path("batch-transfers/<int:pk>/notify/", views.BatchTransferNotifyView.as_view(), name="notify_batch_transfer"),
]