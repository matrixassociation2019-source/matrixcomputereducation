import re
from urllib.parse import quote
from django.conf import settings
from django.db import models
from django.core.validators import FileExtensionValidator
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils.text import slugify
from courses.models import Course
from accounts.models import RoleChoices

def _generate_unique_slug(model_cls, base_text: str, instance_pk=None) -> str:
    base_slug = slugify(base_text or "") or "item"
    slug = base_slug
    counter = 2
    qs = model_cls.objects.all()
    if instance_pk:
        qs = qs.exclude(pk=instance_pk)
    while qs.filter(slug=slug).exists():
        slug = f"{base_slug}-{counter}"
        counter += 1
    return slug

class SiteSettings(models.Model):
    """
    Single-row configuration for the public Matrix Computer Education website.
    All numbers, headings, announcements, contact info, and WhatsApp alert targets
    are editable directly from Django Admin.
    """

    # Top Announcement Bar
    announcement_enabled = models.BooleanField(default=True)
    announcement_text = models.CharField(
        max_length=200,
        default="New Batches Starting Soon — Book Your Free Demo & Career Counselling Session!",
    )

    # Hero Section
    hero_badge = models.CharField(
        max_length=100,
        default="Practical IT & Career Training Institute",
    )
    hero_title = models.CharField(
        max_length=180,
        default="Build Real Tech Skills That Get You Hired.",
    )
    hero_subtitle = models.TextField(
        default=(
            "Hands-on computer education in Python, Web Development, Data Analytics, "
            "Tally, Excel, and Programming — guided by experienced mentors with real-world projects."
        ),
    )
    hero_cta_text = models.CharField(max_length=60, default="Enquire Now")

    # Key Numbers / Trust Strip (Editable anytime from Admin)
    stat_1_value = models.CharField(max_length=30, default="350+")
    stat_1_label = models.CharField(max_length=60, default="Active Students")

    stat_2_value = models.CharField(max_length=30, default="15+")
    stat_2_label = models.CharField(max_length=60, default="Career Courses")

    stat_3_value = models.CharField(max_length=30, default="10+")
    stat_3_label = models.CharField(max_length=60, default="Years of Excellence")

    stat_4_value = models.CharField(max_length=30, default="100%")
    stat_4_label = models.CharField(max_length=60, default="Practical Lab Training")

    # Contact & Footer Details
    institute_name = models.CharField(max_length=120, default="Matrix Computer Education")
    tagline = models.CharField(
        max_length=180,
        default="Empowering students with practical computer & software skills.",
    )
    phone_primary = models.CharField(max_length=25, default="+91 98765 43210")
    phone_secondary = models.CharField(max_length=25, blank=True, default="")
    whatsapp_number = models.CharField(
        max_length=25,
        blank=True,
        default="",
        help_text="Public WhatsApp number for the click-to-chat button (e.g., 919876543210).",
    )
    email = models.EmailField(blank=True, default="info@matrixcomputereducation.in")
    address = models.TextField(
        default="Dahisar East, Mumbai, Maharashtra",
    )
    timings = models.CharField(
        max_length=120,
        default="Mon – Sat: 8:00 AM – 9:00 PM",
    )
    google_maps_url = models.URLField(blank=True, default="")
    instagram_url = models.URLField(blank=True, default="")
    youtube_url = models.URLField(blank=True, default="")

    # Manager WhatsApp Alert Settings (used in Step 2 for public enquiry auto-alerts)
    send_whatsapp_alert_to_manager = models.BooleanField(
        default=True,
        help_text="Automatically send Meta Cloud API WhatsApp alert when a public enquiry is submitted.",
    )
    alert_manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="website_alert_settings",
        limit_choices_to={"groups__name": RoleChoices.MANAGER},
        help_text="Manager whose Employee mobile number receives instant enquiry alerts.",
    )
    fallback_manager_whatsapp = models.CharField(
        max_length=20,
        blank=True,
        default="",
        help_text="Optional override mobile number if no Manager user is selected above.",
    )

    # About Us Page Content (Editable from Admin)
    about_badge = models.CharField(
        max_length=80,
        default="About Matrix Computer Education",
        blank=True,
    )
    about_headline = models.CharField(
        max_length=180,
        default="Practical Computer Education Built for Real Tech Careers.",
    )
    about_story = models.TextField(
        default=(
            "Matrix Computer Education was founded with a straightforward belief: "
            "students learn technology by building, not memorizing slides. "
            "Every batch combines structured concepts with 1-on-1 lab guidance, "
            "real-world projects, and continuous mentor feedback so learners gain "
            "confidence for college projects, internships, and technical jobs."
        ),
        help_text="Main institute story shown on the /about/ page.",
    )
    about_mission = models.TextField(
        default=(
            "To make industry-relevant programming, web development, data, design, "
            "and accounting skills accessible through hands-on practical training."
        ),
    )
    about_vision = models.TextField(
        default=(
            "To be the most trusted local tech training institute where every student "
            "graduates with real portfolio projects and job-ready problem-solving skills."
        ),
    )

    # SEO, WhatsApp Link Preview & Floating Widgets (Editable from Admin)
    seo_meta_description = models.CharField(
        max_length=160,
        default=(
            "Matrix Computer Education — Practical hands-on training in Python, Web Development, "
            "Data Analytics, SQL, Graphics Design, and Tally with 1-on-1 lab guidance."
        ),
        help_text="Default Google search & WhatsApp link preview description (max 160 chars).",
    )
    seo_keywords = models.CharField(
        max_length=255,
        blank=True,
        default=(
            "Matrix Computer Education, computer classes, Python course, web development, "
            "SQL, data analytics, graphics design, Tally, Dahisar East Mumbai"
        ),
    )
    og_image_url = models.URLField(
        blank=True,
        default="",
        help_text="Optional 1200x630 banner URL (Cloudinary) shown when your link is shared on WhatsApp/LinkedIn. Defaults to Matrix logo.",
    )
    whatsapp_prefill_text = models.CharField(
        max_length=180,
        blank=True,
        default="Hi Matrix Computer Education! I would like to know more about your courses and batch timings.",
        help_text="Pre-filled message when visitors tap the floating WhatsApp chat button.",
    )
    show_floating_whatsapp = models.BooleanField(
        default=True,
        help_text="Show the floating WhatsApp chat button & mobile quick-action bar on public pages.",
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Website Settings"
        verbose_name_plural = "Website Settings"

    def __str__(self):
        return f"{self.institute_name} — Public Website Settings"

    @classmethod
    def get_solo(cls):
        """Returns the single SiteSettings record, creating defaults on first visit."""
        obj = cls.objects.select_related("alert_manager", "alert_manager__employee_profile").first()
        if obj is None:
            obj = cls.objects.create()
        return obj

    @property
    def stats_list(self):
        items = [
            (self.stat_1_value, self.stat_1_label),
            (self.stat_2_value, self.stat_2_label),
            (self.stat_3_value, self.stat_3_label),
            (self.stat_4_value, self.stat_4_label),
        ]
        return [{"value": v, "label": l} for v, l in items if v and l]

    @property
    def contact_phone_display(self) -> str:
        return (self.phone_primary or self.phone_secondary or "").strip()

    @property
    def contact_phone_href(self) -> str:
        raw = self.contact_phone_display
        if not raw:
            return ""
        cleaned = re.sub(r"[^\d+]", "", raw)
        return f"tel:{cleaned}" if cleaned else ""

    @property
    def whatsapp_chat_url(self) -> str:
        digits = re.sub(r"\D", "", self.whatsapp_number or "")
        if not digits:
            return ""
        if len(digits) == 10:
            digits = f"91{digits}"
        base_url = f"https://wa.me/{digits}"
        prefill = (self.whatsapp_prefill_text or "").strip()
        return f"{base_url}?text={quote(prefill)}" if prefill else base_url


class PublicCourseCategory(models.Model):
    """
    Public career-track categories displayed as filter pills
    (e.g., Frontend Developer, Full Stack Developer, Data Analyst, Graphics Designer, Accounting).
    """
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    short_description = models.CharField(
        max_length=220,
        blank=True,
        help_text="Optional 1-line intro shown when a student selects this category pill.",
    )
    display_order = models.PositiveSmallIntegerField(default=10)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_order", "name"]
        verbose_name = "Public Course Category"
        verbose_name_plural = "Public Course Categories"

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _generate_unique_slug(PublicCourseCategory, self.name, self.pk)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

class PublicCourse(models.Model):
    """
    Standalone public-facing tech course managed independently of internal MIS courses.
    Supports Many-to-Many categories so one course (e.g., SQL) appears in multiple tracks.
    """
    title = models.CharField(max_length=150)
    slug = models.SlugField(max_length=170, unique=True, blank=True)
    code = models.CharField(
        max_length=30,
        blank=True,
        help_text="Optional short code used in PDF download filenames (e.g., SQL-01, REACT-01).",
    )
    categories = models.ManyToManyField(
        PublicCourseCategory,
        related_name="courses",
        help_text="Select one or more career categories (e.g., SQL -> Full Stack Developer + Data Analyst).",
    )
    short_tagline = models.CharField(
        max_length=200,
        help_text="Concise public description shown on the course card.",
    )
    duration_label = models.CharField(
        max_length=50,
        default="3 Months",
        help_text="Public duration label (e.g., 6 Weeks, 3 Months, 90 Days).",
    )
    level_badge = models.CharField(
        max_length=40,
        default="Beginner to Job-Ready",
        blank=True,
    )
    learning_mode = models.CharField(
        max_length=80,
        default="Offline Classroom + Practical Lab",
        blank=True,
        help_text="Displayed in the course detail highlights card.",
    )
    overview = models.TextField(
        blank=True,
        help_text="Detailed course overview shown on /programs/<slug>/ (falls back to Short Tagline if blank).",
    )
    tools_covered = models.CharField(
        max_length=300,
        blank=True,
        help_text="Comma-separated tools/tech badges (e.g., Python, Django, SQL, Git, VS Code).",
    )
    who_should_join = models.TextField(
        blank=True,
        help_text="Enter one audience point per line (e.g., BSc IT / CS students, Beginners switching to tech).",
    )
    career_outcomes = models.TextField(
        blank=True,
        help_text="Enter one outcome or job role per line (e.g., Junior Backend Developer, Freelance Web Developer).",
    )

    # Visibility & Homepage Curation
    is_published = models.BooleanField(
        default=True,
        help_text="Uncheck to hide this course from the public website without deleting it.",
    )
    is_featured_on_home = models.BooleanField(
        default=False,
        help_text="Feature on the homepage (maximum 3 featured courses are displayed).",
    )
    display_order = models.PositiveSmallIntegerField(default=10)

    # Gated Syllabus PDF (unlocked after fast Name + Mobile submission)
    syllabus_pdf = models.FileField(
        upload_to="website/syllabi/",
        blank=True,
        null=True,
        validators=[FileExtensionValidator(allowed_extensions=["pdf"])],
        help_text="Upload full Syllabus PDF.",
    )
    syllabus_pdf_url = models.URLField(
        blank=True,
        default="",
        help_text="Optional external PDF URL (Cloudinary / Google Drive — recommended on Render).",
    )

    # Optional bridge to internal MIS Course (never required for the website manager)
    mis_course = models.ForeignKey(
        Course,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="public_courses",
        help_text="Optional: link to an internal MIS course so enquiries auto-tag it in MIS.",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_order", "title"]
        verbose_name = "Public Course"
        verbose_name_plural = "Public Courses"

    def save(self, *args, **kwargs):
        if self.code:
            self.code = self.code.strip().upper()
        if not self.slug:
            self.slug = _generate_unique_slug(PublicCourse, self.title, self.pk)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title

    @property
    def has_syllabus_pdf(self) -> bool:
        return bool(self.syllabus_pdf or self.syllabus_pdf_url)

    @property
    def preview_modules(self):
        """Strictly returns at most 3 modules for public preview."""
        return list(self.modules.all()[:3])

    def get_absolute_url(self):
        return reverse("website:course_detail", kwargs={"slug": self.slug})

    @property
    def tools_list(self) -> list[str]:
        return [t.strip() for t in (self.tools_covered or "").split(",") if t.strip()]

    @property
    def who_should_join_list(self) -> list[str]:
        return [
            line.strip("•-* \t")
            for line in (self.who_should_join or "").splitlines()
            if line.strip()
        ]

    @property
    def career_outcomes_list(self) -> list[str]:
        return [
            line.strip("•-* \t")
            for line in (self.career_outcomes or "").splitlines()
            if line.strip()
        ]


class PublicCourseModule(models.Model):
    """Preview syllabus modules (public site renders strictly the first 3 per course)."""
    course = models.ForeignKey(
        PublicCourse,
        on_delete=models.CASCADE,
        related_name="modules",
    )
    order = models.PositiveSmallIntegerField(default=1)
    title = models.CharField(max_length=140)
    topics_preview = models.CharField(
        max_length=220,
        blank=True,
        help_text="Optional short topic list (e.g., SELECT, JOINs, GROUP BY, Subqueries).",
    )

    class Meta:
        ordering = ["order", "pk"]
        verbose_name = "Course Preview Module"
        verbose_name_plural = "Course Preview Modules"

    def __str__(self):
        return f"Module {self.order}: {self.title}"

class StudentTestimonial(models.Model):
    """
    Public student reviews and success stories managed by the Website Content Manager.
    Homepage displays up to 3 featured stories; /stories/ shows all published stories.
    """
    RATING_CHOICES = [(i, f"{i} Star{'s' if i > 1 else ''}") for i in range(1, 6)]

    student_name = models.CharField(max_length=120)
    course = models.ForeignKey(
        PublicCourse,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="testimonials",
        help_text="Optional: link to a published Public Course.",
    )
    course_label = models.CharField(
        max_length=120,
        blank=True,
        help_text="Custom course label if not linked above (e.g., Python & Django, Web Development).",
    )
    achievement_badge = models.CharField(
        max_length=90,
        blank=True,
        help_text="Optional highlight pill (e.g., Placed as Junior Dev, Built 3 Live Projects, Freelance Designer).",
    )
    quote = models.TextField(
        help_text="Student or parent review text.",
    )
    rating = models.PositiveSmallIntegerField(choices=RATING_CHOICES, default=5)

    # Optional student photo (Cloudinary URL recommended on Render; initials avatar used if blank)
    photo = models.FileField(
        upload_to="website/testimonials/",
        blank=True,
        null=True,
        validators=[FileExtensionValidator(allowed_extensions=["jpg", "jpeg", "png", "webp"])],
        help_text="Optional local student photo (JPG/PNG/WebP).",
    )
    photo_url = models.URLField(
        blank=True,
        default="",
        help_text="Optional external photo URL (e.g., Cloudinary — persists across Render redeploys).",
    )

    is_published = models.BooleanField(default=True)
    is_featured_on_home = models.BooleanField(
        default=False,
        help_text="Feature on homepage (maximum 3 testimonials shown on homepage).",
    )
    display_order = models.PositiveSmallIntegerField(default=10)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_order", "-created_at"]
        verbose_name = "Student Testimonial"
        verbose_name_plural = "Student Testimonials"

    def __str__(self):
        return f"{self.student_name} ({self.rating}★)"

    @property
    def display_course(self) -> str:
        if self.course_label.strip():
            return self.course_label.strip()
        if self.course_id:
            return self.course.title
        return "Computer & IT Program"

    @property
    def avatar_src(self) -> str:
        if self.photo_url:
            return self.photo_url
        if self.photo:
            return self.photo.url
        return ""

    @property
    def initials(self) -> str:
        parts = [p[0].upper() for p in (self.student_name or "").split() if p]
        return "".join(parts[:2]) or "ST"

    @property
    def stars_pattern(self) -> list[bool]:
        """Returns a 5-item list of booleans for clean template rendering."""
        return [i < self.rating for i in range(5)]

class GalleryItem(models.Model):
    """
    Campus, lab, seminar, and student project photos for the public website.
    Supports Cloudinary/external image URLs (recommended on Render) or local uploads.
    """
    class Category(models.TextChoices):
        LAB = "LAB", "Computer Lab & Classes"
        SEMINAR = "SEMINAR", "School & College Seminars"
        PROJECTS = "PROJECTS", "Student Projects & Demos"
        EVENTS = "EVENTS", "Events & Certificates"

    title = models.CharField(
        max_length=140,
        help_text="Short photo title (e.g., Web Dev Practical Batch, Dahisar College Seminar).",
    )
    category = models.CharField(
        max_length=20,
        choices=Category.choices,
        default=Category.LAB,
    )
    description = models.CharField(
        max_length=240,
        blank=True,
        help_text="Optional 1-line caption displayed when the photo is opened full-screen.",
    )
    event_date = models.DateField(
        null=True,
        blank=True,
        help_text="Optional date of the seminar, batch, or event.",
    )

    image = models.FileField(
        upload_to="website/gallery/",
        blank=True,
        null=True,
        validators=[FileExtensionValidator(allowed_extensions=["jpg", "jpeg", "png", "webp"])],
        help_text="Optional local photo upload (JPG/PNG/WebP).",
    )
    image_url = models.URLField(
        blank=True,
        default="",
        help_text="External photo URL (e.g., Cloudinary — persists across Render redeploys).",
    )

    is_published = models.BooleanField(default=True)
    is_featured_on_home = models.BooleanField(
        default=False,
        help_text="Feature on the homepage (maximum 6 gallery photos shown on homepage).",
    )
    display_order = models.PositiveSmallIntegerField(default=10)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_order", "-event_date", "-created_at"]
        verbose_name = "Gallery Photo"
        verbose_name_plural = "Gallery Photos"

    def clean(self):
        super().clean()
        if not self.image and not (self.image_url or "").strip():
            raise ValidationError("Provide either an External Image URL or upload a local Image file.")

    def __str__(self):
        return f"{self.title} ({self.get_category_display()})"

    @property
    def photo_src(self) -> str:
        if self.image_url:
            return self.image_url
        if self.image:
            return self.image.url
        return ""

class PublicCourseFAQ(models.Model):
    """Course-specific FAQs rendered as an accordion on /programs/<slug>/."""
    course = models.ForeignKey(
        PublicCourse,
        on_delete=models.CASCADE,
        related_name="faqs",
    )
    order = models.PositiveSmallIntegerField(default=1)
    question = models.CharField(max_length=220)
    answer = models.TextField()

    class Meta:
        ordering = ["order", "pk"]
        verbose_name = "Course FAQ"
        verbose_name_plural = "Course FAQs"

    def __str__(self):
        return f"{self.course.title} — {self.question[:60]}"

class PublicMentor(models.Model):
    """
    Public-facing instructor/mentor profiles shown on /about/.
    Kept separate from internal MIS Employee records so Website Content Manager
    controls public bios, skills, and visibility safely.
    """
    name = models.CharField(max_length=120)
    role_title = models.CharField(
        max_length=120,
        help_text="Public designation (e.g., Senior Python & Web Mentor, Data & SQL Instructor).",
    )
    experience_label = models.CharField(
        max_length=60,
        blank=True,
        help_text="Optional experience tag (e.g., 5+ Years Teaching & Dev).",
    )
    specialties = models.CharField(
        max_length=250,
        blank=True,
        help_text="Comma-separated skills (e.g., Python, Django, SQL, React, Git).",
    )
    bio = models.TextField(
        help_text="Short mentor introduction and teaching focus.",
    )

    photo = models.FileField(
        upload_to="website/mentors/",
        blank=True,
        null=True,
        validators=[FileExtensionValidator(allowed_extensions=["jpg", "jpeg", "png", "webp"])],
        help_text="Optional local photo upload (JPG/PNG/WebP).",
    )
    photo_url = models.URLField(
        blank=True,
        default="",
        help_text="Optional external photo URL (e.g., Cloudinary — persists across Render redeploys).",
    )

    linkedin_url = models.URLField(blank=True, default="")
    github_url = models.URLField(blank=True, default="")

    is_published = models.BooleanField(default=True)
    display_order = models.PositiveSmallIntegerField(default=10)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_order", "name"]
        verbose_name = "Public Mentor"
        verbose_name_plural = "Public Mentors"

    def __str__(self):
        return f"{self.name} — {self.role_title}"

    @property
    def avatar_src(self) -> str:
        if self.photo_url:
            return self.photo_url
        if self.photo:
            return self.photo.url
        return ""

    @property
    def initials(self) -> str:
        parts = [p[0].upper() for p in (self.name or "").split() if p]
        return "".join(parts[:2]) or "MT"

    @property
    def specialties_list(self) -> list[str]:
        return [s.strip() for s in (self.specialties or "").split(",") if s.strip()]