from django.contrib import admin
from .models import Course


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "category", "duration_display", "course_fee", "has_exam", "is_active")
    list_filter = ("category", "has_exam", "is_active")
    search_fields = ("code", "name", "description")