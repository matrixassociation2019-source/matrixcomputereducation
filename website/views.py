from django.core.cache import cache
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.db.models import Avg, Count, Prefetch, Q
from django.http import FileResponse, Http404,HttpResponse, JsonResponse
from django.utils.html import escape
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from enquiries.models import Enquiry, OnlinePlatform
from whatsapp.services import send_website_enquiry_manager_alert

from .forms import PublicEnquiryForm, QuickSyllabusUnlockForm
from .models import (
    GalleryItem,
    PublicCourse,
    PublicCourseCategory,
    PublicMentor,
    SiteSettings,
    StudentTestimonial,
)

_SYLLABUS_SIGNER = TimestampSigner(salt="matrix-syllabus-pdf-v1")


def _client_ip(request) -> str:
    xff = (request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",")[0].strip()
    return xff or request.META.get("REMOTE_ADDR", "unknown")


def _is_rate_limited(request, scope: str, limit: int = 6, window_seconds: int = 600) -> bool:
    key = f"web_rl:{scope}:{_client_ip(request)}"
    count = cache.get(key, 0)
    if count >= limit:
        return True
    cache.set(key, count + 1, timeout=window_seconds)
    return False


def _active_categories_qs():
    """Active public tech categories that have at least 1 published course."""
    return (
        PublicCourseCategory.objects.filter(
            is_active=True,
            courses__is_published=True,
        )
        .annotate(
            course_count=Count("courses", filter=Q(courses__is_published=True), distinct=True)
        )
        .order_by("display_order", "name")
        .distinct()
    )


def _published_courses_qs():
    active_cats = PublicCourseCategory.objects.filter(is_active=True).order_by("display_order", "name")
    return (
        PublicCourse.objects.filter(is_published=True)
        .select_related("mis_course")
        .prefetch_related(
            Prefetch("categories", queryset=active_cats),
            "modules",
        )
        .order_by("display_order", "title")
    )


def _save_public_enquiry(
    *,
    name: str,
    mobile_no: str,
    public_course: PublicCourse | None = None,
    preferred_center=None,
    notes: str = "",
    trigger_label: str = "Website Enquiry",
) -> tuple[Enquiry, bool]:
    """
    Creates or updates an Enquiry by unique mobile_no, logs the public tech course
    in notes, links `mis_course` if configured, and tags source as INTERNET / Matrix Website.
    """
    web_platform, _ = OnlinePlatform.objects.get_or_create(name="Matrix Website")
    stamp = timezone.localtime().strftime("%d %b %Y %I:%M %p")
    entry_line = f"[{stamp} | {trigger_label}]"
    if public_course:
        entry_line += f" Course: {public_course.title}"
    if notes:
        entry_line += f" — {notes.strip()}"

    enquiry = Enquiry.objects.filter(mobile_no=mobile_no).first()
    created = False

    if enquiry is None:
        enquiry = Enquiry.objects.create(
            name=name,
            mobile_no=mobile_no,
            preferred_center=preferred_center,
            source=Enquiry.Source.INTERNET,
            online_platform=web_platform,
            status=Enquiry.Status.NEW,
            notes=entry_line,
        )
        created = True
    else:
        update_fields = ["updated_at", "notes"]
        enquiry.notes = f"{enquiry.notes}\n{entry_line}".strip() if enquiry.notes else entry_line
        if preferred_center and not enquiry.preferred_center_id:
            enquiry.preferred_center = preferred_center
            update_fields.append("preferred_center")
        if enquiry.status == Enquiry.Status.NOT_INTERESTED:
            enquiry.status = Enquiry.Status.NEW
            update_fields.append("status")
        enquiry.save(update_fields=update_fields)

    if public_course and public_course.mis_course_id:
        enquiry.interested_courses.add(public_course.mis_course_id)

    return enquiry, created

def _published_testimonials_qs():
    return (
        StudentTestimonial.objects.filter(is_published=True)
        .select_related("course")
        .order_by("display_order", "-created_at")
    )

def _published_gallery_qs():
    return (
        GalleryItem.objects.filter(is_published=True)
        .filter(Q(image_url__gt="") | Q(image__gt=""))
        .order_by("display_order", "-event_date", "-created_at")
    )

class HomeView(View):
    template_name = "website/home.html"

    def get(self, request):
        site_settings = SiteSettings.get_solo()
        published_qs = _published_courses_qs()

        # Strictly 3 courses on the homepage
        featured = list(published_qs.filter(is_featured_on_home=True)[:3])
        if len(featured) < 3:
            featured_ids = [c.pk for c in featured]
            extras = list(published_qs.exclude(pk__in=featured_ids)[: 3 - len(featured)])
            featured.extend(extras)

        # Strictly 3 Testimonials on the homepage
        testimonials_qs = _published_testimonials_qs()
        featured_testimonials = list(testimonials_qs.filter(is_featured_on_home=True)[:3])
        if len(featured_testimonials) < 3:
            used_ids = [t.pk for t in featured_testimonials]
            extras = list(testimonials_qs.exclude(pk__in=used_ids)[: 3 - len(featured_testimonials)])
            featured_testimonials.extend(extras)

        # gallery 6 featured photos
        gallery_qs = _published_gallery_qs()
        featured_gallery = list(gallery_qs.filter(is_featured_on_home=True)[:6])
        if len(featured_gallery) < 6:
            used_gallery_ids = [g.pk for g in featured_gallery]
            extras = list(gallery_qs.exclude(pk__in=used_gallery_ids)[: 6 - len(featured_gallery)])
            featured_gallery.extend(extras)

        return render(
            request,
            self.template_name,
            {
                "site": site_settings,
                "featured_courses": featured,
                "featured_testimonials": featured_testimonials,
                "total_testimonials_count": testimonials_qs.count(),
                "categories": list(_active_categories_qs()),
                "enquiry_form": PublicEnquiryForm(),
                "syllabus_form": QuickSyllabusUnlockForm(),
                "featured_gallery": featured_gallery,
                "total_gallery_count": gallery_qs.count(),
            },
        )


class ProgramCatalogView(View):
    """Category-wise public tech course catalog (supports Many-to-Many categories)."""
    template_name = "website/catalog.html"

    def get(self, request):
        site_settings = SiteSettings.get_solo()
        selected_slug = (request.GET.get("category") or "").strip()

        categories = list(_active_categories_qs())
        courses_qs = _published_courses_qs()
        active_category = None

        if selected_slug:
            active_category = next((c for c in categories if c.slug == selected_slug), None)
            if active_category:
                courses_qs = courses_qs.filter(categories=active_category).distinct()

        return render(
            request,
            self.template_name,
            {
                "site": site_settings,
                "categories": categories,
                "active_category": active_category,
                "selected_slug": active_category.slug if active_category else "",
                "courses": list(courses_qs),
                "total_published_count": PublicCourse.objects.filter(is_published=True).count(),
                "syllabus_form": QuickSyllabusUnlockForm(),
            },
        )


class PublicEnquirySubmitView(View):
    """AJAX / POST handler for public homepage enquiry + automatic Manager WhatsApp alert."""

    def post(self, request):
        if request.POST.get("website_url"):
            return JsonResponse({"ok": True, "message": "Thank you! Our team will contact you shortly."})

        if _is_rate_limited(request, "enquiry"):
            return JsonResponse(
                {"ok": False, "error": "Too many requests. Please wait a few minutes and try again."},
                status=429,
            )

        form = PublicEnquiryForm(request.POST)
        if not form.is_valid():
            first_err = next(iter(form.errors.values()))[0]
            return JsonResponse({"ok": False, "error": first_err}, status=400)

        cd = form.cleaned_data
        public_course = cd.get("course")
        enquiry, _ = _save_public_enquiry(
            name=cd["name"],
            mobile_no=cd["mobile_no"],
            public_course=public_course,
            preferred_center=cd.get("preferred_center"),
            notes=cd.get("notes", ""),
            trigger_label="Website Enquiry",
        )

        site_settings = SiteSettings.get_solo()
        send_website_enquiry_manager_alert(
            enquiry,
            site_settings=site_settings,
            trigger_label="Website Enquiry",
            requested_course_name=public_course.title if public_course else "",
        )

        return JsonResponse({
            "ok": True,
            "message": f"Thank you, {enquiry.name}! Your enquiry has been received. Our counsellor will reach out soon.",
        })


class SyllabusUnlockView(View):
    """Fast 2-field (Name + Mobile) submit -> Enquiry + Manager WhatsApp alert."""

    def post(self, request):
        if request.POST.get("website_url"):
            return JsonResponse({
                "ok": True,
                "message": "Thank you! Our team will send you the syllabus PDF in a few minutes.",
            })

        if _is_rate_limited(request, "syllabus"):
            return JsonResponse(
                {"ok": False, "error": "Too many requests. Please wait a few minutes and try again."},
                status=429,
            )

        form = QuickSyllabusUnlockForm(request.POST)
        if not form.is_valid():
            first_err = next(iter(form.errors.values()))[0]
            return JsonResponse({"ok": False, "error": first_err}, status=400)

        cd = form.cleaned_data
        public_course = get_object_or_404(
            PublicCourse.objects.select_related("mis_course"),
            pk=cd["course_id"],
            is_published=True,
        )

        enquiry, _ = _save_public_enquiry(
            name=cd["name"],
            mobile_no=cd["mobile_no"],
            public_course=public_course,
            trigger_label="Syllabus PDF Request",
        )

        site_settings = SiteSettings.get_solo()
        send_website_enquiry_manager_alert(
            enquiry,
            site_settings=site_settings,
            trigger_label="Syllabus PDF Request",
            requested_course_name=public_course.title,
        )

        return JsonResponse({
            "ok": True,
            "message": (
                f"Thank you, {enquiry.name}! Our team will send you the "
                f"{public_course.title} syllabus PDF in a few minutes."
            ),
        })


class SyllabusDownloadView(View):
    """Serves the signed Syllabus PDF (valid for 15 minutes after Name + Mobile submission)."""

    def get(self, request, token):
        try:
            course_id = _SYLLABUS_SIGNER.unsign(token, max_age=900)
        except (BadSignature, SignatureExpired):
            raise Http404("This syllabus download link has expired. Please request it again.")

        public_course = get_object_or_404(
            PublicCourse,
            pk=course_id,
            is_published=True,
        )

        if public_course.syllabus_pdf:
            prefix = public_course.code or public_course.slug
            return FileResponse(
                public_course.syllabus_pdf.open("rb"),
                as_attachment=True,
                filename=f"{prefix}_Syllabus.pdf",
                content_type="application/pdf",
            )

        if public_course.syllabus_pdf_url:
            return redirect(public_course.syllabus_pdf_url)

        raise Http404("Syllabus PDF is not uploaded for this course yet.")

class StudentStoriesView(View):
    """Dedicated public Student Testimonials & Success Stories page."""
    template_name = "website/stories.html"

    def get(self, request):
        site_settings = SiteSettings.get_solo()
        all_qs = _published_testimonials_qs()

        stats = all_qs.aggregate(avg_rating=Avg("rating"), total=Count("id"))
        avg_rating = round(stats["avg_rating"] or 0, 1)

        # Build unique course filter labels from published stories
        testimonials = list(all_qs)
        course_filters = sorted({t.display_course for t in testimonials})

        return render(
            request,
            self.template_name,
            {
                "site": site_settings,
                "testimonials": testimonials,
                "course_filters": course_filters,
                "avg_rating": avg_rating,
                "total_reviews": stats["total"] or 0,
            },
        )

class GalleryView(View):
    """Dedicated public Campus, Lab & Seminar Photo Gallery with category filters."""
    template_name = "website/gallery.html"

    def get(self, request):
        site_settings = SiteSettings.get_solo()
        items = list(_published_gallery_qs())

        # Count photos per category so only non-empty filter pills appear
        counts = {}
        for item in items:
            counts[item.category] = counts.get(item.category, 0) + 1

        gallery_categories = [
            {"code": code, "label": label, "count": counts[code]}
            for code, label in GalleryItem.Category.choices
            if counts.get(code)
        ]

        return render(
            request,
            self.template_name,
            {
                "site": site_settings,
                "gallery_items": items,
                "gallery_categories": gallery_categories,
                "total_photos": len(items),
            },
        )

class ProgramDetailView(View):
    """
    Dedicated public Course Detail Page (/programs/<slug>/).
    Shows overview, tools, audience, outcomes, strictly 3 syllabus modules,
    course FAQs, course-linked student reviews, related courses, and pre-selected enquiry form.
    """
    template_name = "website/course_detail.html"

    def get(self, request, slug):
        site_settings = SiteSettings.get_solo()
        course = get_object_or_404(
            _published_courses_qs().prefetch_related("faqs"),
            slug=slug,
        )

        # Published reviews specifically linked to this course
        course_testimonials = list(
            _published_testimonials_qs().filter(course=course)[:3]
        )

        # Up to 3 related courses sharing at least one active category
        category_ids = [c.pk for c in course.categories.all()]
        related_courses = []
        if category_ids:
            related_courses = list(
                _published_courses_qs()
                .filter(categories__id__in=category_ids)
                .exclude(pk=course.pk)
                .distinct()[:3]
            )

        return render(
            request,
            self.template_name,
            {
                "site": site_settings,
                "course": course,
                "course_testimonials": course_testimonials,
                "related_courses": related_courses,
                "enquiry_form": PublicEnquiryForm(initial={"course": course}),
                "syllabus_form": QuickSyllabusUnlockForm(),
            },
        )

class AboutView(View):
    """Public About Us & Mentors showcase page (/about/)."""
    template_name = "website/about.html"

    def get(self, request):
        site_settings = SiteSettings.get_solo()
        mentors = list(
            PublicMentor.objects.filter(is_published=True).order_by("display_order", "name")
        )

        teaching_pillars = [
            {
                "num": "01",
                "title": "1-on-1 Practical Lab Guidance",
                "desc": "Dedicated computer lab time where instructors review your code, formulas, and designs line-by-line instead of rushing theory.",
            },
            {
                "num": "02",
                "title": "Project-First Learning",
                "desc": "Every career track culminates in practical projects you can demo in college vivas, client pitches, or technical interviews.",
            },
            {
                "num": "03",
                "title": "Flexible Batch Schedules",
                "desc": "Morning, afternoon, and evening weekday batches designed to fit cleanly around school, college, and work routines.",
            },
            {
                "num": "04",
                "title": "Structured Career Roadmaps",
                "desc": "Clear progression from fundamentals to job-ready tools, backed by assessments, mock guidance, and verified certificates.",
            },
        ]

        return render(
            request,
            self.template_name,
            {
                "site": site_settings,
                "mentors": mentors,
                "teaching_pillars": teaching_pillars,
            },
        )

class RobotsTxtView(View):
    """Serves /robots.txt allowing public pages and blocking all internal MIS routes."""

    def get(self, request):
        sitemap_url = request.build_absolute_uri(reverse("website:sitemap_xml"))
        lines = [
            "User-agent: *",
            "Allow: /",
            "Disallow: /admin/",
            "Disallow: /accounts/",
            "Disallow: /dashboard/",
            "Disallow: /centers/",
            "Disallow: /courses/",
            "Disallow: /enquiries/",
            "Disallow: /students/",
            "Disallow: /attendance/",
            "Disallow: /exams/",
            "Disallow: /certificates/",
            "Disallow: /reports/",
            "Disallow: /employees/",
            "Disallow: /whatsapp/",
            "Disallow: /enquiry/",
            "Disallow: /syllabus/",
            "",
            f"Sitemap: {sitemap_url}",
        ]
        return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


class SitemapXmlView(View):
    """Dynamically generates /sitemap.xml for all public pages and published courses."""

    def get(self, request):
        site_settings = SiteSettings.get_solo()
        default_lastmod = site_settings.updated_at.strftime("%Y-%m-%d")

        static_entries = [
            (reverse("website:home"), default_lastmod, "weekly", "1.0"),
            (reverse("website:catalog"), default_lastmod, "weekly", "0.9"),
            (reverse("website:about"), default_lastmod, "monthly", "0.8"),
            (reverse("website:stories"), default_lastmod, "weekly", "0.8"),
            (reverse("website:gallery"), default_lastmod, "weekly", "0.7"),
        ]

        url_blocks = []
        for path, lastmod, freq, priority in static_entries:
            loc = escape(request.build_absolute_uri(path))
            url_blocks.append(
                f"  <url>\n"
                f"    <loc>{loc}</loc>\n"
                f"    <lastmod>{lastmod}</lastmod>\n"
                f"    <changefreq>{freq}</changefreq>\n"
                f"    <priority>{priority}</priority>\n"
                f"  </url>"
            )

        published_courses = PublicCourse.objects.filter(is_published=True).only(
            "slug", "updated_at"
        )
        for course in published_courses:
            loc = escape(request.build_absolute_uri(course.get_absolute_url()))
            lastmod = course.updated_at.strftime("%Y-%m-%d")
            url_blocks.append(
                f"  <url>\n"
                f"    <loc>{loc}</loc>\n"
                f"    <lastmod>{lastmod}</lastmod>\n"
                f"    <changefreq>weekly</changefreq>\n"
                f"    <priority>0.85</priority>\n"
                f"  </url>"
            )

        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "\n".join(url_blocks)
            + "\n</urlset>\n"
        )
        return HttpResponse(xml, content_type="application/xml; charset=utf-8")