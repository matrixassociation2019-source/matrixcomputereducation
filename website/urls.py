from django.urls import path

from . import views

app_name = "website"

urlpatterns = [
    path("", views.HomeView.as_view(), name="home"),
    path("about/", views.AboutView.as_view(), name="about"),
    path("programs/", views.ProgramCatalogView.as_view(), name="catalog"),
    path("programs/<slug:slug>/", views.ProgramDetailView.as_view(), name="course_detail"),
    path("stories/", views.StudentStoriesView.as_view(), name="stories"),
    path("gallery/", views.GalleryView.as_view(), name="gallery"),
    path("enquiry/submit/", views.PublicEnquirySubmitView.as_view(), name="enquiry_submit"),
    path("syllabus/unlock/", views.SyllabusUnlockView.as_view(), name="syllabus_unlock"),
    path("syllabus/download/<str:token>/", views.SyllabusDownloadView.as_view(), name="syllabus_download"),
    path("robots.txt", views.RobotsTxtView.as_view(), name="robots_txt"),
    path("sitemap.xml", views.SitemapXmlView.as_view(), name="sitemap_xml"),
]