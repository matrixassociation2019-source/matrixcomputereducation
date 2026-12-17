from django.urls import path
from .views import FinancialSummaryView, OverdueFeeReportView, ReportsHubView

app_name = "reports"

urlpatterns = [
    path("", ReportsHubView.as_view(), name="hub"),
    path("finance/", FinancialSummaryView.as_view(), name="finance"),
    path("overdue/", OverdueFeeReportView.as_view(), name="overdue"),
    # Phase 2 routes will plug in cleanly here:
    # path("trainers/", ...),
    # path("courses-batches/", ...),
    # path("counsellors/", ...),
    # path("students/", ...),
]