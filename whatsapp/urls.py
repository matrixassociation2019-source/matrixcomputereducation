# whatsapp/urls.py
from django.urls import path
from . import views

app_name = "whatsapp"

urlpatterns = [
    path("", views.WhatsAppHubView.as_view(), name="hub"),
    path("templates/", views.TemplateListView.as_view(), name="template_list"),
    path("templates/add/", views.TemplateCreateView.as_view(), name="template_create"),
    path("templates/<int:pk>/edit/", views.TemplateUpdateView.as_view(), name="template_edit"),
    path("templates/<int:pk>/toggle/", views.TemplateToggleActiveView.as_view(), name="template_toggle"),
    path("templates/<int:pk>/reset/", views.TemplateResetView.as_view(), name="template_reset"),
    path("api/prepare/", views.WhatsAppPrepareAPIView.as_view(), name="api_prepare"),
    path("api/send/", views.WhatsAppSendAPIView.as_view(), name="api_send"),
    path("meta-test/", views.WhatsAppMetaTestView.as_view(), name="meta_test"),
    path("webhook/", views.WhatsAppMetaWebhookView.as_view(), name="meta_webhook"),
    path("templates/sync-meta/",views.SyncMetaTemplatesView.as_view(),name="sync_meta_templates"),
]