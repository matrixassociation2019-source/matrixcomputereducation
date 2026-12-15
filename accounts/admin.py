from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from .models import FeeChangeRequest, PasswordResetOTP, User, UserProfile


class UserProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    inlines = [UserProfileInline]
    list_display = ("username", "email", "get_roles", "is_active", "is_staff")
    list_filter = ("groups", "is_active", "is_staff")

    @admin.display(description="Assigned Roles")
    def get_roles(self, obj):
        return ", ".join(obj.role_names) or "-"


@admin.register(PasswordResetOTP)
class PasswordResetOTPAdmin(admin.ModelAdmin):
    list_display = ("user", "email", "mobile", "sent_via_email", "sent_via_whatsapp", "is_used", "expires_at")
    readonly_fields = ("otp_hash", "created_at")


@admin.register(FeeChangeRequest)
class FeeChangeRequestAdmin(admin.ModelAdmin):
    list_display = ("target_type", "target_record_id", "requested_by", "current_amount", "requested_amount", "status", "created_at")
    list_filter = ("status", "target_type")