from django.urls import path,include
from .views import DashboardView,ManagerActionsView

urlpatterns = [
    path("", DashboardView.as_view(), name="dashboard"),
    path("manager-actions/", ManagerActionsView.as_view(), name="manager_actions"),
    ]