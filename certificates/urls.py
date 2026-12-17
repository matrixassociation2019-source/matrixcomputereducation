# certificates/urls.py
from django.urls import path
from . import views

app_name = "certificates"

urlpatterns = [
    path("", views.CertificateListView.as_view(), name="certificate_list"),
    path("session/<int:session_pk>/bulk-status/", views.CertificateSessionBulkUpdateView.as_view(), name="session_bulk_status"),
    path("<int:pk>/quick-status/", views.CertificateQuickStatusView.as_view(), name="quick_status"),
    path("<int:pk>/edit/", views.CertificateUpdateView.as_view(), name="certificate_edit"),
    path("<int:pk>/print/", views.CertificatePrintView.as_view(), name="certificate_print"),
]