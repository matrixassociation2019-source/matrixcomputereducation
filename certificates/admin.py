# certificates/admin.py
from django.contrib import admin
from .models import Certificate


@admin.register(Certificate)
class CertificateAdmin(admin.ModelAdmin):
    list_display = ("certificate_no", "student_exam", "status", "created_in_graphic_date", "printed_date", "given_date")
    list_filter = ("status",)