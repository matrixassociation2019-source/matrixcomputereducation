from django.contrib import admin
from .models import Enquiry, FollowUpLog, LeadImportBatch, Institution, OnlinePlatform

class FollowUpLogInline(admin.TabularInline):
    model = FollowUpLog
    extra = 0
    readonly_fields = ("actor", "created_at")


@admin.register(Enquiry)
class EnquiryAdmin(admin.ModelAdmin):
    inlines = [FollowUpLogInline]
    list_display = ("name", "mobile_no", "status", "assigned_counsellor", "assigned_telecaller", "next_followup_at", "followup_reminder_sent")
    list_filter = ("status", "source", "admission_probability", "assigned_counsellor", "assigned_telecaller")
    search_fields = ("name", "mobile_no", "alt_mobile_no")


@admin.register(LeadImportBatch)
class LeadImportBatchAdmin(admin.ModelAdmin):
    list_display = ("id", "uploaded_by", "assigned_telecaller", "total_rows", "imported_count", "duplicate_skipped_count", "created_at")


@admin.register(Institution)
class InstitutionAdmin(admin.ModelAdmin):
    list_display = ("name", "institution_type", "area", "contact_person", "last_seminar_date", "is_active")
    list_filter = ("institution_type", "is_active")
    search_fields = ("name", "area")


@admin.register(OnlinePlatform)
class OnlinePlatformAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active")

