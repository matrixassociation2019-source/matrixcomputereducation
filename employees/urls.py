# employees/urls.py
from django.urls import path
from . import views

app_name = "employees"

urlpatterns = [
    path("", views.EmployeeListView.as_view(), name="employee_list"),
    path("add/", views.EmployeeCreateView.as_view(), name="employee_create"),
    path("<int:pk>/", views.EmployeeDetailView.as_view(), name="employee_detail"),
    path("<int:pk>/edit/", views.EmployeeUpdateView.as_view(), name="employee_edit"),
    path("<int:pk>/toggle-active/", views.EmployeeToggleActiveView.as_view(), name="employee_toggle_active"),
    path("<int:pk>/reset-password/", views.EmployeePasswordResetView.as_view(), name="employee_reset_password"),
    path("<int:pk>/delete/", views.EmployeeDeleteView.as_view(), name="employee_delete"),

    path("<int:pk>/shifts/add/", views.EmployeeShiftCreateView.as_view(), name="shift_add"),
    path("<int:pk>/shifts/<int:shift_pk>/delete/", views.EmployeeShiftDeleteView.as_view(), name="shift_delete"),
]