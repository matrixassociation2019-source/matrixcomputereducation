# whatsapp/admin.py
from django.contrib import admin
from .models import WhatsAppLog, WhatsAppTemplate


@admin.register(WhatsAppTemplate)
class WhatsAppTemplateAdmin(admin.ModelAdmin):
    list_display = ("title", "event_code", "category", "default_recipient_type", "is_active", "updated_at")
    list_filter = ("category", "is_active", "default_recipient_type")
    search_fields = ("title", "event_code", "body")


@admin.register(WhatsAppLog)
class WhatsAppLogAdmin(admin.ModelAdmin):
    list_display = ("sent_at", "event_code", "recipient_name", "recipient_phone", "provider", "status", "sent_by")
    list_filter = ("status", "provider", "event_code", "recipient_type")
    search_fields = ("recipient_name", "recipient_phone", "rendered_message", "reference_key")
