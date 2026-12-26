from django.urls import path
from . import views

app_name = "enquiries"

urlpatterns = [
    path("", views.EnquiryListView.as_view(), name="enquiry_list"),
    path("add/", views.EnquiryCreateView.as_view(), name="enquiry_create"),
    path("bulk-upload/", views.BulkLeadUploadView.as_view(), name="bulk_upload"),
    path("reassign/", views.ManagerBulkReassignView.as_view(), name="bulk_reassign"),
    path("<int:pk>/", views.EnquiryDetailView.as_view(), name="enquiry_detail"),
    path("<int:pk>/edit/", views.EnquiryUpdateView.as_view(), name="enquiry_update"),
    path("<int:pk>/delete/", views.EnquiryDeleteView.as_view(), name="enquiry_delete"),
    path("<int:pk>/log-call/", views.LogFollowUpView.as_view(), name="log_followup"),
    path("<int:pk>/whatsapp-notify/", views.EnquiryWhatsAppNotifyView.as_view(), name="enquiry_whatsapp_notify"),
    path("institutions/", views.InstitutionListView.as_view(), name="institution_list"),
    path("institutions/add/", views.InstitutionCreateView.as_view(), name="institution_create"),
    path("institutions/<int:pk>/edit/", views.InstitutionUpdateView.as_view(), name="institution_update"),
    path("telecaller-report/", views.TelecallerReportView.as_view(), name="telecaller_report"),
    path("bulk-send-due-followups/",views.BulkSendDueFollowUpAlertsView.as_view(),name="bulk_send_due_followups"),
]