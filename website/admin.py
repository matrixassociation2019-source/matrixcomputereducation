from django.contrib import admin
from django.db.models import Count, Q
from .models import (
    GalleryItem,
    PublicCourse,
    PublicCourseCategory,
    PublicCourseFAQ,
    PublicCourseModule,
    PublicMentor,
    SiteSettings,
    StudentTestimonial,
)

@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        (
            "Top Announcement & Hero Banner",
            {
                "fields": (
                    "announcement_enabled",
                    "announcement_text",
                    "hero_badge",
                    "hero_title",
                    "hero_subtitle",
                    "hero_cta_text",
                )
            },
        ),
        (
            "Key Numbers (Trust Strip)",
            {
                "fields": (
                    ("stat_1_value", "stat_1_label"),
                    ("stat_2_value", "stat_2_label"),
                    ("stat_3_value", "stat_3_label"),
                    ("stat_4_value", "stat_4_label"),
                )
            },
        ),
        (
            "Institute Contact & Footer",
            {
                "fields": (
                    "institute_name",
                    "tagline",
                    ("phone_primary", "phone_secondary"),
                    ("whatsapp_number", "email"),
                    "address",
                    "timings",
                    "google_maps_url",
                    ("instagram_url", "youtube_url"),
                )
            },
        ),
        (
            "Public Enquiry WhatsApp Alert (Manager)",
            {
                "fields": (
                    "send_whatsapp_alert_to_manager",
                    "alert_manager",
                    "fallback_manager_whatsapp",
                )
            },
        ),
        (
            "About Us Page Content",
            {
                "fields": (
                    "about_badge",
                    "about_headline",
                    "about_story",
                    "about_mission",
                    "about_vision",
                )
            },
        ),
        (
            "SEO, Link Preview & Floating Widgets",
            {
                "fields": (
                    "seo_meta_description",
                    "seo_keywords",
                    "og_image_url",
                    "show_floating_whatsapp",
                    "whatsapp_prefill_text",
                )
            },
        ),
    )

    def has_add_permission(self, request):
        # Allow creating only if no SiteSettings row exists yet
        return not SiteSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PublicCourseCategory)
class PublicCourseCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "published_courses_count", "display_order", "is_active")
    list_editable = ("display_order", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "short_description")
    prepopulated_fields = {"slug": ("name",)}

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            _pub_count=Count("courses", filter=Q(courses__is_published=True), distinct=True)
        )

    @admin.display(description="Published Courses", ordering="_pub_count")
    def published_courses_count(self, obj):
        return obj._pub_count


class PublicCourseModuleInline(admin.TabularInline):
    model = PublicCourseModule
    extra = 3
    max_num = 10
    fields = ("order", "title", "topics_preview")

class PublicCourseFAQInline(admin.TabularInline):
    model = PublicCourseFAQ
    extra = 2
    fields = ("order", "question", "answer")

@admin.register(PublicCourse)
class PublicCourseAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "category_list",
        "duration_label",
        "is_published",
        "is_featured_on_home",
        "display_order",
        "has_syllabus_pdf",
    )
    list_filter = ("is_published", "is_featured_on_home", "categories")
    list_editable = ("is_published", "is_featured_on_home", "display_order")
    search_fields = ("title", "code", "short_tagline", "categories__name")
    prepopulated_fields = {"slug": ("title",)}
    filter_horizontal = ("categories",)
    inlines = [PublicCourseModuleInline, PublicCourseFAQInline]
    fieldsets = (
        (
            "Course Info (Public View)",
            {
                "fields": (
                    ("title", "code"),
                    "slug",
                    "categories",
                    "short_tagline",
                    ("duration_label", "level_badge"),
                )
            },
        ),
        (
            "Course Detail Page Content",
            {
                "fields": (
                    "overview",
                    "tools_covered",
                    "who_should_join",
                    "career_outcomes",
                )
            },
        ),
        (
            "Website Visibility & Homepage Placement",
            {
                "fields": (
                    ("is_published", "is_featured_on_home", "display_order"),
                )
            },
        ),
        (
            "Gated Full Syllabus PDF",
            {
                "fields": ("syllabus_pdf", "syllabus_pdf_url"),
            },
        ),
        (
            "Optional MIS Link",
            {
                "classes": ("collapse",),
                "fields": ("mis_course",),
            },
        ),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("categories")

    @admin.display(description="Categories")
    def category_list(self, obj):
        return ", ".join(c.name for c in obj.categories.all()) or "—"

    @admin.display(boolean=True, description="Syllabus PDF")
    def has_syllabus_pdf(self, obj):
        return obj.has_syllabus_pdf

@admin.register(StudentTestimonial)
class StudentTestimonialAdmin(admin.ModelAdmin):
    list_display = (
        "student_name",
        "display_course",
        "achievement_badge",
        "rating",
        "is_published",
        "is_featured_on_home",
        "display_order",
    )
    list_filter = ("is_published", "is_featured_on_home", "rating", "course")
    list_editable = ("is_published", "is_featured_on_home", "display_order")
    search_fields = ("student_name", "course_label", "achievement_badge", "quote")
    fieldsets = (
        (
            "Student & Review",
            {
                "fields": (
                    ("student_name", "rating"),
                    ("course", "course_label"),
                    "achievement_badge",
                    "quote",
                )
            },
        ),
        (
            "Student Photo (Optional — Initials Avatar Shown If Blank)",
            {
                "fields": ("photo_url", "photo"),
            },
        ),
        (
            "Website Visibility",
            {
                "fields": (("is_published", "is_featured_on_home", "display_order"),),
            },
        ),
    )

@admin.register(GalleryItem)
class GalleryItemAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "category",
        "event_date",
        "has_photo",
        "is_published",
        "is_featured_on_home",
        "display_order",
    )
    list_filter = ("category", "is_published", "is_featured_on_home")
    list_editable = ("is_published", "is_featured_on_home", "display_order")
    search_fields = ("title", "description")
    fieldsets = (
        (
            "Photo Details",
            {
                "fields": (
                    "title",
                    ("category", "event_date"),
                    "description",
                )
            },
        ),
        (
            "Photo Source (Cloudinary URL Recommended on Render)",
            {
                "fields": ("image_url", "image"),
            },
        ),
        (
            "Website Visibility",
            {
                "fields": (("is_published", "is_featured_on_home", "display_order"),),
            },
        ),
    )

    @admin.display(boolean=True, description="Photo Ready")
    def has_photo(self, obj):
        return bool(obj.photo_src)

@admin.register(PublicMentor)
class PublicMentorAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "role_title",
        "experience_label",
        "has_photo",
        "is_published",
        "display_order",
    )
    list_filter = ("is_published",)
    list_editable = ("is_published", "display_order")
    search_fields = ("name", "role_title", "specialties", "bio")
    fieldsets = (
        (
            "Mentor Profile",
            {
                "fields": (
                    ("name", "role_title"),
                    "experience_label",
                    "specialties",
                    "bio",
                )
            },
        ),
        (
            "Photo & Social Links (Optional)",
            {
                "fields": (
                    "photo_url",
                    "photo",
                    ("linkedin_url", "github_url"),
                )
            },
        ),
        (
            "Website Visibility",
            {
                "fields": (("is_published", "display_order"),),
            },
        ),
    )

    @admin.display(boolean=True, description="Photo")
    def has_photo(self, obj):
        return bool(obj.avatar_src)