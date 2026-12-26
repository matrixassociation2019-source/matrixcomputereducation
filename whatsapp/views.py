import hashlib
import hmac
import json

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices, User
from students.models import Student

from .defaults import (
    DEFAULT_TEMPLATES_MAP,
    PLACEHOLDER_GROUPS,
    ensure_default_templates,
    reset_template_to_default,
)
from .forms import WhatsAppTemplateForm
from .models import RecipientType, WhatsAppLog, WhatsAppTemplate
from .services import (
    dispatch_whatsapp,
    get_provider,
    get_user_phone,
    is_meta_configured,
    process_meta_webhook_payload,
    render_template_body,
    resolve_context_and_recipients,
    send_meta_test_message,
    user_can_use_template,
    sync_meta_template_statuses
)

EXTRA_CONTEXT_KEYS = (
    "amount",
    "unmarked_count",
    "remarks",
    "date",
    "courses",
    "receipt_no",
    "payment_mode",
    "trainer_name",
    "center_name",
)


class WhatsAppHubView(LoginRequiredMixin, View):
    """
    Central WhatsApp Audit Log & Command Hub:
    - Managers see all institute logs + link to Manager Template Studio + 1-click Meta API test.
    - Non-manager staff see only logs they sent.
    """
    template_name = "whatsapp/hub.html"

    def get(self, request):
        ensure_default_templates()
        is_manager = getattr(request.user, "is_manager", False)

        qs = WhatsAppLog.objects.select_related("template", "sent_by", "student", "target_user")
        if not is_manager:
            qs = qs.filter(sent_by=request.user)

        event_filter = (request.GET.get("event") or "").strip()
        status_filter = (request.GET.get("status") or "").strip()
        q = (request.GET.get("q") or "").strip()

        if event_filter:
            qs = qs.filter(event_code=event_filter)
        if status_filter:
            qs = qs.filter(status=status_filter)
        if q:
            qs = qs.filter(
                Q(recipient_name__icontains=q)
                | Q(recipient_phone__icontains=q)
                | Q(rendered_message__icontains=q)
            )

        today = timezone.localdate()
        base_stats_qs = WhatsAppLog.objects.all() if is_manager else WhatsAppLog.objects.filter(sent_by=request.user)

        return render(
            request,
            self.template_name,
            {
                "logs": qs[:100],
                "provider": get_provider(),
                "meta_configured": is_meta_configured(),
                "meta_api_version": getattr(settings, "WHATSAPP_META_API_VERSION", "v27.0"),
                "manager_phone": get_user_phone(request.user) if is_manager else "",
                "is_manager": is_manager,
                "templates": WhatsAppTemplate.objects.order_by("title"),
                "selected_event": event_filter,
                "selected_status": status_filter,
                "q": q,
                "kpis": {
                    "today": base_stats_qs.filter(sent_at__date=today).count(),
                    "total": base_stats_qs.count(),
                    "delivered": base_stats_qs.filter(
                        status__in=(WhatsAppLog.Status.DELIVERED, WhatsAppLog.Status.READ)
                    ).count(),
                    "failed": base_stats_qs.filter(status=WhatsAppLog.Status.FAILED).count(),
                    "active_templates": WhatsAppTemplate.objects.filter(is_active=True).count(),
                },
            },
        )


class WhatsAppMetaTestView(RoleRequiredMixin, View):
    """
    Manager-only 1-click Meta Cloud API connection test.
    Sends Meta's pre-approved `hello_world` (en_US) template directly so credentials
    can be verified before switching WHATSAPP_PROVIDER to meta_cloud_api.
    """
    allowed_roles = [RoleChoices.MANAGER]

    def post(self, request):
        phone = (request.POST.get("test_phone") or "").strip() or get_user_phone(request.user)
        result = send_meta_test_message(phone, sent_by=request.user)

        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse(result, status=200 if result.get("ok") else 400)

        if result.get("ok"):
            messages.success(
                request,
                f"Meta Cloud API test sent to {phone}! (wamid: {result.get('external_message_id') or 'queued'})",
            )
        else:
            messages.error(request, result.get("error") or "Meta Cloud API test failed.")
        return redirect("whatsapp:hub")


@method_decorator(csrf_exempt, name="dispatch")
class WhatsAppMetaWebhookView(View):
    """
    Meta WhatsApp Cloud API Webhook endpoint (`/whatsapp/webhook/`):
    - GET: completes Meta's hub.challenge verification handshake.
    - POST: verifies X-Hub-Signature-256 (if WHATSAPP_META_APP_SECRET is set)
      and updates WhatsAppLog records to DELIVERED / READ / FAILED in real time.
    """

    def get(self, request):
        mode = request.GET.get("hub.mode", "")
        token = request.GET.get("hub.verify_token", "")
        challenge = request.GET.get("hub.challenge", "")
        expected_token = getattr(settings, "WHATSAPP_META_VERIFY_TOKEN", "").strip()

        if mode == "subscribe" and expected_token and hmac.compare_digest(token, expected_token):
            return HttpResponse(challenge, content_type="text/plain", status=200)
        return HttpResponse("Forbidden", status=403)

    def post(self, request):
        app_secret = getattr(settings, "WHATSAPP_META_APP_SECRET", "").strip()
        if app_secret:
            sig_header = request.headers.get("X-Hub-Signature-256", "")
            expected_sig = "sha256=" + hmac.new(
                app_secret.encode("utf-8"),
                request.body,
                hashlib.sha256,
            ).hexdigest()
            if not sig_header or not hmac.compare_digest(sig_header, expected_sig):
                return HttpResponse("Invalid signature", status=403)

        try:
            payload = json.loads(request.body.decode("utf-8") or "{}")
        except ValueError:
            return HttpResponse("Invalid JSON", status=400)

        process_meta_webhook_payload(payload)
        return HttpResponse("OK", status=200)


class TemplateListView(RoleRequiredMixin, View):
    """Manager-only Template Studio directory."""
    template_name = "whatsapp/template_list.html"
    allowed_roles = [RoleChoices.MANAGER]

    def get(self, request):
        ensure_default_templates()
        templates = WhatsAppTemplate.objects.select_related("updated_by").order_by("-is_active", "title")
        return render(
            request,
            self.template_name,
            {
                "templates": templates,
                "provider": get_provider(),
                "factory_codes": set(DEFAULT_TEMPLATES_MAP.keys()),
            },
        )


class TemplateCreateView(RoleRequiredMixin, View):
    template_name = "whatsapp/template_form.html"
    allowed_roles = [RoleChoices.MANAGER]

    def get(self, request):
        return render(
            request,
            self.template_name,
            {
                "form": WhatsAppTemplateForm(),
                "is_edit": False,
                "placeholder_groups": PLACEHOLDER_GROUPS,
            },
        )

    def post(self, request):
        form = WhatsAppTemplateForm(request.POST)
        if form.is_valid():
            tpl = form.save(commit=False)
            tpl.updated_by = request.user
            tpl.save()
            messages.success(request, f"Created WhatsApp template '{tpl.title}'.")
            return redirect("whatsapp:template_list")
        return render(
            request,
            self.template_name,
            {
                "form": form,
                "is_edit": False,
                "placeholder_groups": PLACEHOLDER_GROUPS,
            },
        )


class TemplateUpdateView(RoleRequiredMixin, View):
    template_name = "whatsapp/template_form.html"
    allowed_roles = [RoleChoices.MANAGER]

    def get(self, request, pk):
        tpl = get_object_or_404(WhatsAppTemplate, pk=pk)
        return render(
            request,
            self.template_name,
            {
                "form": WhatsAppTemplateForm(instance=tpl),
                "tpl": tpl,
                "is_edit": True,
                "has_default": tpl.event_code in DEFAULT_TEMPLATES_MAP,
                "placeholder_groups": PLACEHOLDER_GROUPS,
            },
        )

    def post(self, request, pk):
        tpl = get_object_or_404(WhatsAppTemplate, pk=pk)
        form = WhatsAppTemplateForm(request.POST, instance=tpl)
        if form.is_valid():
            updated = form.save(commit=False)
            updated.updated_by = request.user
            updated.save()
            messages.success(request, f"Updated template '{updated.title}'.")
            return redirect("whatsapp:template_list")
        return render(
            request,
            self.template_name,
            {
                "form": form,
                "tpl": tpl,
                "is_edit": True,
                "has_default": tpl.event_code in DEFAULT_TEMPLATES_MAP,
                "placeholder_groups": PLACEHOLDER_GROUPS,
            },
        )


class TemplateToggleActiveView(RoleRequiredMixin, View):
    allowed_roles = [RoleChoices.MANAGER]

    def post(self, request, pk):
        tpl = get_object_or_404(WhatsAppTemplate, pk=pk)
        tpl.is_active = not tpl.is_active
        tpl.updated_by = request.user
        tpl.save(update_fields=["is_active", "updated_by", "updated_at"])
        state = "activated" if tpl.is_active else "paused"
        messages.info(request, f"Template '{tpl.title}' {state}.")
        return redirect("whatsapp:template_list")


class TemplateResetView(RoleRequiredMixin, View):
    allowed_roles = [RoleChoices.MANAGER]

    def post(self, request, pk):
        tpl = get_object_or_404(WhatsAppTemplate, pk=pk)
        if reset_template_to_default(tpl, user=request.user):
            messages.success(request, f"Restored '{tpl.title}' to default wording.")
        else:
            messages.warning(request, "This is a custom template with no factory default.")
        return redirect("whatsapp:template_edit", pk=tpl.pk)


class WhatsAppPrepareAPIView(LoginRequiredMixin, View):
    """
    GET /whatsapp/api/prepare/?event=FEE_OVERDUE&schedule_id=12&student_id=5&timelog_id=9&target_user_id=3
    Returns eligible templates, rendered previews, resolved recipients, extra_context, and anti-spam last-sent info.
    """

    def get(self, request):
        ensure_default_templates()
        requested_event = (request.GET.get("event") or "").strip().upper()
        student_id = request.GET.get("student_id")
        schedule_id = request.GET.get("schedule_id")
        timelog_id = request.GET.get("timelog_id")
        target_user_id = request.GET.get("target_user_id")

        extra = {
            k: request.GET.get(k)
            for k in EXTRA_CONTEXT_KEYS
            if request.GET.get(k)
        }

        resolved = resolve_context_and_recipients(
            student_id=student_id,
            schedule_id=schedule_id,
            timelog_id=timelog_id,
            target_user_id=target_user_id,
            extra=extra,
        )

        is_manager = getattr(request.user, "is_manager", False)
        all_active = list(WhatsAppTemplate.objects.filter(is_active=True).order_by("title"))
        usable = [t for t in all_active if user_can_use_template(request.user, t)]

        templates_payload = []
        selected_tpl_id = None
        for t in usable:
            if requested_event and t.event_code == requested_event:
                selected_tpl_id = t.pk
            templates_payload.append({
                "id": t.pk,
                "event_code": t.event_code,
                "title": t.title,
                "meta_template_name": t.meta_template_name or "",
                "default_recipient_type": t.default_recipient_type,
                "allowed_recipient_types": t.allowed_recipient_types or [],
                "rendered_body": render_template_body(t.body, resolved["context"]),
                "edit_url": reverse("whatsapp:template_edit", kwargs={"pk": t.pk}) if is_manager else "",
            })

        if selected_tpl_id is None and templates_payload:
            selected_tpl_id = templates_payload[0]["id"]

        last_sent = None
        if resolved["reference_key"]:
            last_log = (
                WhatsAppLog.objects.filter(reference_key=resolved["reference_key"])
                .select_related("sent_by")
                .first()
            )
            if last_log:
                sender = (
                    (last_log.sent_by.get_full_name() or last_log.sent_by.username)
                    if last_log.sent_by
                    else "Auto"
                )
                last_sent = (
                    f"Last sent on {timezone.localtime(last_log.sent_at).strftime('%d %b %Y, %I:%M %p')} "
                    f"to {last_log.recipient_name} by {sender}"
                )

        return JsonResponse({
            "ok": True,
            "provider": get_provider(),
            "is_manager": is_manager,
            "reference_key": resolved["reference_key"],
            "student_id": resolved["student"].pk if resolved["student"] else None,
            "target_user_id": resolved["target_user"].pk if resolved["target_user"] else None,
            "selected_template_id": selected_tpl_id,
            "templates": templates_payload,
            "recipients": resolved["recipients"],
            "extra_context": extra,
            "last_sent": last_sent,
        })


class WhatsAppSendAPIView(LoginRequiredMixin, View):
    """
    POST /whatsapp/api/send/
    Enforces template access rules, resolves template context for Meta {{1}}, {{2}} parameters,
    dispatches via wa.me or Meta Cloud API v27.0, and writes WhatsAppLog.
    """

    def post(self, request):
        tpl_id = (request.POST.get("template_id") or "").strip()
        recipient_phone = (request.POST.get("recipient_phone") or "").strip()
        recipient_name = (request.POST.get("recipient_name") or "").strip() or "Recipient"
        recipient_type = (request.POST.get("recipient_type") or RecipientType.CUSTOM).strip()
        if recipient_type not in RecipientType.values:
            recipient_type = RecipientType.CUSTOM

        reference_key = (request.POST.get("reference_key") or "").strip()
        student_id = (request.POST.get("student_id") or "").strip()
        target_user_id = (request.POST.get("target_user_id") or "").strip()
        submitted_message = (request.POST.get("message") or "").strip()

        if not tpl_id.isdigit():
            return JsonResponse({"ok": False, "error": "Please select a valid template."}, status=400)

        tpl = get_object_or_404(WhatsAppTemplate, pk=int(tpl_id))
        if not user_can_use_template(request.user, tpl):
            return JsonResponse({"ok": False, "error": "You do not have permission to use this template."}, status=403)

        is_manager = getattr(request.user, "is_manager", False)
        if not submitted_message:
            return JsonResponse({"ok": False, "error": "Message cannot be empty."}, status=400)

        schedule_id = reference_key.split(":")[1] if reference_key.startswith("schedule:") else None
        timelog_id = reference_key.split(":")[1] if reference_key.startswith("timelog:") else None

        extra = {}
        try:
            parsed = json.loads(request.POST.get("extra_context") or "{}")
            if isinstance(parsed, dict):
                extra = {
                    k: str(v)
                    for k, v in parsed.items()
                    if k in EXTRA_CONTEXT_KEYS and v is not None and v != ""
                }
        except ValueError:
            extra = {}

        resolved = resolve_context_and_recipients(
            student_id=student_id or None,
            schedule_id=schedule_id,
            timelog_id=timelog_id,
            target_user_id=target_user_id or None,
            extra=extra,
        )

        # Non-managers always send exact template wording; Managers may customize free-form text
        final_message = submitted_message if is_manager else render_template_body(tpl.body, resolved["context"])

        student = Student.objects.filter(pk=int(student_id)).first() if student_id.isdigit() else None
        target_user = User.objects.filter(pk=int(target_user_id)).first() if target_user_id.isdigit() else None

        result = dispatch_whatsapp(
            event_code=tpl.event_code,
            recipient_phone=recipient_phone,
            recipient_name=recipient_name,
            recipient_type=recipient_type,
            message_text=final_message,
            sent_by=request.user,
            template=tpl,
            student=student,
            target_user=target_user,
            reference_key=reference_key,
            template_context=resolved["context"],
        )
        status_code = 200 if result["ok"] else 400
        return JsonResponse(result, status=status_code)

class SyncMetaTemplatesView(LoginRequiredMixin, View):
    def post(self, request):
        # Match your existing Manager-only permission check
        if not (request.user.is_superuser or getattr(request.user, "role", "") == "MANAGER"):
            raise PermissionDenied("Only Managers can sync Meta templates.")

        try:
            s = sync_meta_template_statuses()
            msg = (
                f"Meta sync complete ({s['total_mapped']} mapped): "
                f"{s['approved']} Approved, {s['pending']} Pending, "
                f"{s['rejected']} Rejected/Paused, {s['mismatch']} Language Mismatch, "
                f"{s['not_found']} Not Found."
            )
            if s["marketing_reclassified"]:
                msg += f" Warning: {s['marketing_reclassified']} template(s) classified as MARKETING."
                messages.warning(request, msg)
            else:
                messages.success(request, msg)
        except Exception as exc:
            messages.error(request, f"Meta template sync failed: {exc}")

        return redirect("whatsapp:template_list")