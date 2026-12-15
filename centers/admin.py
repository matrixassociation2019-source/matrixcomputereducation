from django.contrib import admin
from .models import Batch, BatchCategory, Center, CenterCapacity


class CenterCapacityInline(admin.TabularInline):
    model = CenterCapacity
    extra = 1


@admin.register(BatchCategory)
class BatchCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "resource_label", "is_active")


@admin.register(Center)
class CenterAdmin(admin.ModelAdmin):
    inlines = [CenterCapacityInline]
    list_display = ("name", "contact_no", "open_time", "close_time", "is_active")
    filter_horizontal = ("present_counsellors",)


@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ("name", "center", "category", "start_time", "end_time", "duration_display", "is_active")
    list_filter = ("center", "category", "is_active")