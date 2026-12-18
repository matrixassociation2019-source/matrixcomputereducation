# employees/admin.py
from django.contrib import admin
from .models import Employee


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ("employee_code", "full_name", "designation", "primary_center", "employment_type", "joining_date", "is_active")
    list_filter = ("employment_type", "primary_center", "user__is_active")
    search_fields = ("employee_code", "user__username", "user__first_name", "user__last_name", "mobile_no")
