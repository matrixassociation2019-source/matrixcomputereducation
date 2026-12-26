import csv
import io
from datetime import datetime
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from accounts.mixins import ManagerOnlyDeleteMixin, OwnRecordsQuerysetMixin, RoleRequiredMixin
from accounts.models import RoleChoices, User
from whatsapp.services import (
    auto_send_due_enquiry_telecaller_updates,
    auto_send_enquiry_telecaller_assigned,
    get_due_enquiry_followups_queryset,
    get_enquiry_whatsapp_log_map,
    get_provider,
    get_user_display_name,
    get_user_phone,
    normalize_phone,
    send_enquiry_info_whatsapp,
    send_enquiry_telecaller_update_whatsapp,
)
from .forms import BulkLeadUploadForm, EnquiryForm, FollowUpLogForm, InstitutionForm, ManagerReassignForm
from .models import Enquiry, FollowUpLog, Institution, LeadImportBatch, normalize_mobile


def _get_active_telecallers_with_phone():
    """Returns active TeleCallers annotated with phone availability for dropdowns."""
    tcs = list(
        User.objects.filter(groups__name=RoleChoices.TELECALLER, is_active=True)
        .select_related("employee_profile")
        .distinct()
        .order_by("first_name", "username")
    )
    for tc in tcs:
        tc.display_name = get_user_display_name(tc)
        tc.has_wa_phone = bool(normalize_phone(get_user_phone(tc)))
    return tcs


class EnquiryListView(OwnRecordsQuerysetMixin, ListView):
    model = Enquiry
    template_name = "enquiries/enquiry_list.html"
    context_object_name = "enquiries"
    owner_lookup_map = {
        RoleChoices.COUNSELLOR: "assigned_counsellor",
        RoleChoices.TELECALLER: "assigned_telecaller",
    }

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                "assigned_counsellor",
                "assigned_telecaller",
                "assigned_telecaller__employee_profile",
                "preferred_center",
                "preferred_batch",
                "online_platform",
                "institution",
                "referred_by_trainer",
            )
            .prefetch_related("interested_courses")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        now = timezone.now()
        qs = self.get_queryset()
        enquiries = list(context["enquiries"])

        user = self.request.user
        can_send_wa = bool(user.is_manager or user.is_counsellor)
        wa_log_map = get_enquiry_whatsapp_log_map([e.pk for e in enquiries]) if can_send_wa else {}

        for e in enquiries:
            e.can_send_wa = bool(
                user.is_manager or (user.is_counsellor and e.assigned_counsellor_id == user.pk)
            )
            e.has_enquiry_phone = bool(normalize_phone(e.mobile_no))
            e.has_assigned_tc_phone = bool(
                e.assigned_telecaller and normalize_phone(get_user_phone(e.assigned_telecaller))
            )
            e.enquiry_wa_log = wa_log_map.get((e.pk, "ENQUIRY"))
            e.telecaller_wa_log = wa_log_map.get((e.pk, "TELECALLER"))

        context["enquiries"] = enquiries
        context["can_send_enquiry_wa"] = can_send_wa
        context["wa_provider"] = get_provider()
        context["active_telecallers"] = _get_active_telecallers_with_phone() if can_send_wa else []
        context["due_followups"] = qs.filter(next_followup_at__lte=now).exclude(
            status__in=[Enquiry.Status.CONVERTED, Enquiry.Status.NOT_INTERESTED]
        )
        context["fresh_leads"] = qs.filter(status=Enquiry.Status.NEW)
        context["reassign_form"] = ManagerReassignForm() if user.is_manager else None
        context["due_followup_alerts_count"] = (
            get_due_enquiry_followups_queryset(now, lead_minutes=5).count()
            if user.is_manager
            else 0
        )
        return context


class EnquiryDetailView(OwnRecordsQuerysetMixin, DetailView):
    model = Enquiry
    template_name = "enquiries/enquiry_detail.html"
    context_object_name = "enquiry"
    owner_lookup_map = {
        RoleChoices.COUNSELLOR: "assigned_counsellor",
        RoleChoices.TELECALLER: "assigned_telecaller",
    }

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                "assigned_counsellor",
                "assigned_counsellor__employee_profile",
                "assigned_telecaller",
                "assigned_telecaller__employee_profile",
                "preferred_center",
                "preferred_batch",
                "online_platform",
                "institution",
                "referred_by_trainer",
            )
            .prefetch_related("interested_courses")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        e = self.object
        can_send_wa = bool(
            user.is_manager or (user.is_counsellor and e.assigned_counsellor_id == user.pk)
        )
        wa_log_map = get_enquiry_whatsapp_log_map([e.pk]) if can_send_wa else {}

        context["followup_form"] = FollowUpLogForm()
        context["logs"] = e.followup_logs.select_related("actor")
        context["can_send_enquiry_wa"] = can_send_wa
        context["wa_provider"] = get_provider()
        context["has_enquiry_phone"] = bool(normalize_phone(e.mobile_no))
        context["has_assigned_tc_phone"] = bool(
            e.assigned_telecaller and normalize_phone(get_user_phone(e.assigned_telecaller))
        )
        context["enquiry_wa_log"] = wa_log_map.get((e.pk, "ENQUIRY"))
        context["telecaller_wa_log"] = wa_log_map.get((e.pk, "TELECALLER"))
        context["active_telecallers"] = _get_active_telecallers_with_phone() if can_send_wa else []
        return context


class EnquiryWhatsAppNotifyView(RoleRequiredMixin, View):
    """
    1-click WhatsApp dispatch for Enquiries:
    - Manager: allowed on ALL enquiries.
    - Counsellor: allowed ONLY on enquiries assigned to them (`assigned_counsellor == request.user`).
    - action='enquiry_info': sends ENQUIRY_INFO to the lead (`enquiry.mobile_no`).
    - action='telecaller_update': sends ENQUIRY_TELECALLER_UPDATE to assigned TeleCaller
      (or selected active TeleCaller via `telecaller_id` if none is assigned).
    Works in free `wa_me` mode now and sends directly in 1 click when `meta_cloud_api` is enabled.
    """
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR]

    def post(self, request, pk):
        enquiry = get_object_or_404(
            Enquiry.objects.select_related(
                "assigned_counsellor",
                "assigned_counsellor__employee_profile",
                "assigned_telecaller",
                "assigned_telecaller__employee_profile",
                "preferred_center",
                "preferred_batch",
            ).prefetch_related("interested_courses"),
            pk=pk,
        )

        # Strict ownership guard for Counsellors
        if not request.user.is_manager and enquiry.assigned_counsellor_id != request.user.pk:
            raise PermissionDenied("You can only send WhatsApp messages for your own assigned enquiries.")

        action = (request.POST.get("action") or "enquiry_info").strip()
        is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

        if action == "telecaller_update":
            raw_tc_id = (request.POST.get("telecaller_id") or "").strip()
            custom_note = (request.POST.get("custom_note") or "").strip()
            selected_tc = None

            if raw_tc_id.isdigit():
                selected_tc = (
                    User.objects.filter(
                        pk=int(raw_tc_id),
                        groups__name=RoleChoices.TELECALLER,
                        is_active=True,
                    )
                    .select_related("employee_profile")
                    .first()
                )
                if not selected_tc:
                    err = {"ok": False, "error": "Selected TeleCaller is not active or valid."}
                    if is_ajax:
                        return JsonResponse(err, status=400)
                    messages.error(request, err["error"])
                    return redirect("enquiries:enquiry_detail", pk=enquiry.pk)

            result = send_enquiry_telecaller_update_whatsapp(
                enquiry,
                telecaller=selected_tc,
                sent_by=request.user,
                custom_note=custom_note,
            )
        else:
            result = send_enquiry_info_whatsapp(enquiry, sent_by=request.user)

        if is_ajax:
            return JsonResponse(result, status=200 if result.get("ok") else 400)

        if result.get("ok"):
            if result.get("provider") == "wa_me" and result.get("wa_url"):
                return redirect(result["wa_url"])
            messages.success(request, f"WhatsApp message sent for {enquiry.name}.")
        else:
            messages.error(request, result.get("error") or "Could not send WhatsApp message.")

        next_url = (request.POST.get("next") or "").strip()
        if next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect("enquiries:enquiry_detail", pk=enquiry.pk)


class EnquiryCreateView(RoleRequiredMixin, CreateView):
    model = Enquiry
    form_class = EnquiryForm
    template_name = "enquiries/enquiry_form.html"
    success_url = reverse_lazy("enquiries:enquiry_list")
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR]

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        if self.request.user.is_counsellor and not self.request.user.is_manager:
            form.instance.assigned_counsellor = self.request.user

        # Save Enquiry + interested_courses M2M first so template gets full course list
        response = super().form_valid(form)

        if self.object.assigned_telecaller_id:
            auto_send_enquiry_telecaller_assigned(
                self.object,
                sent_by=self.request.user,
                is_reassignment=False,
            )
        return response


class EnquiryUpdateView(OwnRecordsQuerysetMixin, UpdateView):
    model = Enquiry
    form_class = EnquiryForm
    template_name = "enquiries/enquiry_form.html"
    success_url = reverse_lazy("enquiries:enquiry_list")
    owner_lookup_map = {
        RoleChoices.COUNSELLOR: "assigned_counsellor",
        RoleChoices.TELECALLER: "assigned_telecaller",
    }

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        # Read pre-save values from DB because form.is_valid() already mutated self.object in memory
        prev = (
            Enquiry.objects.filter(pk=self.object.pk)
            .values("assigned_telecaller_id", "next_followup_at")
            .first()
            or {}
        )
        old_tc_id = prev.get("assigned_telecaller_id")
        old_next_followup_at = prev.get("next_followup_at")

        # Reset reminder flag if follow-up time was manually rescheduled on the edit form
        if form.instance.next_followup_at != old_next_followup_at:
            form.instance.followup_reminder_sent = False

        response = super().form_valid(form)

        new_tc_id = self.object.assigned_telecaller_id
        if new_tc_id and new_tc_id != old_tc_id:
            auto_send_enquiry_telecaller_assigned(
                self.object,
                sent_by=self.request.user,
                is_reassignment=bool(old_tc_id),
            )
        return response


class EnquiryDeleteView(ManagerOnlyDeleteMixin, DeleteView):
    model = Enquiry
    template_name = "enquiries/confirm_delete.html"
    success_url = reverse_lazy("enquiries:enquiry_list")


class LogFollowUpView(RoleRequiredMixin, View):
    """1-click call logging scoped strictly to Manager, assigned Counsellor, or assigned TeleCaller."""
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR, RoleChoices.TELECALLER]

    def _get_scoped_queryset(self, user):
        qs = Enquiry.objects.all()
        if user.is_manager:
            return qs
        role_q = Q()
        if user.is_counsellor:
            role_q |= Q(assigned_counsellor=user)
        if user.is_telecaller:
            role_q |= Q(assigned_telecaller=user)
        return qs.filter(role_q).distinct() if role_q else qs.none()

    def post(self, request, pk):
        enquiry = get_object_or_404(self._get_scoped_queryset(request.user), pk=pk)
        form = FollowUpLogForm(request.POST)
        if form.is_valid():
            log = form.save(commit=False)
            log.enquiry = enquiry
            log.actor = request.user
            log.save()
            messages.success(request, f"Call logged for {enquiry.name}.")
        else:
            messages.error(request, "Could not log call. Please check the form.")
        return redirect("enquiries:enquiry_detail", pk=enquiry.pk)


class BulkLeadUploadView(RoleRequiredMixin, View):
    """Allows Counsellors & Managers to upload CSV leads and assign them to a TeleCaller."""
    template_name = "enquiries/bulk_upload.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR]

    def get(self, request):
        form = BulkLeadUploadForm(user=request.user)
        return render(request, self.template_name, {"form": form})

    def post(self, request):
        form = BulkLeadUploadForm(request.POST, request.FILES, user=request.user)

        if form.is_valid():
            csv_file = form.cleaned_data["csv_file"]
            telecaller = form.cleaned_data["assigned_telecaller"]
            source = form.cleaned_data["source"]
            institution = form.cleaned_data.get("institution") if source == Enquiry.Source.SEMINAR else None
            online_platform = form.cleaned_data.get("online_platform") if source == Enquiry.Source.INTERNET else None
            counsellor = (
                request.user
                if (request.user.is_counsellor and not request.user.is_manager)
                else form.cleaned_data.get("assigned_counsellor")
            )

            raw_bytes = csv_file.read()
            try:
                decoded = raw_bytes.decode("utf-8-sig")
            except UnicodeDecodeError:
                decoded = raw_bytes.decode("latin-1")
            reader = csv.DictReader(io.StringIO(decoded))

            existing_mobiles = set(Enquiry.objects.values_list("mobile_no", flat=True))
            to_create = []
            total_rows = 0
            duplicates = 0

            for row in reader:
                total_rows += 1
                raw_mobile = (row.get("mobile_no") or "").strip()
                name = (row.get("name") or "Unknown").strip()
                try:
                    clean_mobile = normalize_mobile(raw_mobile)
                except ValidationError:
                    duplicates += 1
                    continue

                if clean_mobile in existing_mobiles:
                    duplicates += 1
                    continue

                existing_mobiles.add(clean_mobile)
                to_create.append(
                    Enquiry(
                        name=name,
                        mobile_no=clean_mobile,
                        alt_mobile_no=(row.get("alt_mobile_no") or "").strip(),
                        notes=(row.get("notes") or "").strip(),
                        source=source,
                        institution=institution,
                        online_platform=online_platform,
                        assigned_counsellor=counsellor,
                        assigned_telecaller=telecaller,
                        created_by=request.user,
                    )
                )

            Enquiry.objects.bulk_create(to_create)
            LeadImportBatch.objects.create(
                uploaded_by=request.user,
                assigned_counsellor=counsellor,
                assigned_telecaller=telecaller,
                total_rows=total_rows,
                imported_count=len(to_create),
                duplicate_skipped_count=duplicates,
            )
            messages.success(
                request,
                f"Bulk import complete: {len(to_create)} leads assigned to {telecaller.username}, {duplicates} duplicates/invalid skipped.",
            )
            return redirect("enquiries:enquiry_list")

        return render(request, self.template_name, {"form": form})


class ManagerBulkReassignView(RoleRequiredMixin, View):
    """Manager-only endpoint to change Counsellor/TeleCaller ownership on selected leads."""
    allowed_roles = [RoleChoices.MANAGER]

    def post(self, request):
        enquiry_ids = request.POST.getlist("enquiry_ids")
        form = ManagerReassignForm(request.POST)
        if enquiry_ids and form.is_valid():
            updates = {}
            new_tc = form.cleaned_data.get("assigned_telecaller")
            if form.cleaned_data.get("assigned_counsellor"):
                updates["assigned_counsellor"] = form.cleaned_data["assigned_counsellor"]
            if new_tc:
                updates["assigned_telecaller"] = new_tc

            if updates:
                # Capture only active enquiries whose TeleCaller actually changed
                changed_tc_ids = []
                if new_tc:
                    changed_tc_ids = list(
                        Enquiry.objects.filter(pk__in=enquiry_ids)
                        .exclude(assigned_telecaller_id=new_tc.pk)
                        .exclude(status__in=[Enquiry.Status.CONVERTED, Enquiry.Status.NOT_INTERESTED])
                        .values_list("pk", flat=True)
                    )

                count = Enquiry.objects.filter(pk__in=enquiry_ids).update(**updates)

                wa_sent = 0
                wa_capped = 0
                if changed_tc_ids:
                    limit = getattr(settings, "WHATSAPP_BULK_REASSIGN_AUTO_SEND_LIMIT", 15)
                    to_notify_ids = changed_tc_ids[:limit]
                    wa_capped = max(len(changed_tc_ids) - limit, 0)

                    reassigned_enquiries = (
                        Enquiry.objects.filter(pk__in=to_notify_ids)
                        .select_related("assigned_telecaller", "assigned_telecaller__employee_profile")
                        .prefetch_related("interested_courses")
                    )
                    for enq in reassigned_enquiries:
                        res = auto_send_enquiry_telecaller_assigned(
                            enq,
                            sent_by=request.user,
                            is_reassignment=True,
                        )
                        if res and res.get("ok"):
                            wa_sent += 1

                msg = f"Reassigned {count} enquiries successfully."
                if wa_sent:
                    msg += f" Sent {wa_sent} WhatsApp update(s) to {get_user_display_name(new_tc)}."
                if wa_capped and wa_sent:
                    msg += f" ({wa_capped} additional lead(s) skipped to stay within bulk WhatsApp cap of {limit}.)"
                messages.success(request, msg)
        else:
            messages.error(request, "Select at least one enquiry and a staff member.")
        return redirect("enquiries:enquiry_list")


class InstitutionListView(RoleRequiredMixin, ListView):
    model = Institution
    template_name = "enquiries/institution_list.html"
    context_object_name = "institutions"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR]

    def get_queryset(self):
        return Institution.objects.annotate(enquiry_count=Count("enquiries")).order_by("-enquiry_count", "name")


class InstitutionCreateView(RoleRequiredMixin, CreateView):
    model = Institution
    form_class = InstitutionForm
    template_name = "enquiries/institution_form.html"
    success_url = reverse_lazy("enquiries:institution_list")
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR]


class InstitutionUpdateView(RoleRequiredMixin, UpdateView):
    model = Institution
    form_class = InstitutionForm
    template_name = "enquiries/institution_form.html"
    success_url = reverse_lazy("enquiries:institution_list")
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR]


class TelecallerReportView(RoleRequiredMixin, View):
    template_name = "enquiries/telecaller_report.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR, RoleChoices.TELECALLER]

    def get(self, request):
        today = timezone.localdate()

        date_str = request.GET.get("date")
        month_str = request.GET.get("month")

        try:
            selected_date = datetime.strptime(date_str, "%Y-%m-%d").date() if date_str else today
        except ValueError:
            selected_date = today

        try:
            selected_month = datetime.strptime(month_str, "%Y-%m").date() if month_str else today.replace(day=1)
        except ValueError:
            selected_month = today.replace(day=1)

        # Scope users: Managers -> all TeleCallers; Counsellors -> TeleCallers on their leads; TeleCallers -> self
        telecallers = User.objects.filter(groups__name=RoleChoices.TELECALLER, is_active=True).distinct()
        if not request.user.is_manager:
            if request.user.is_counsellor:
                my_tc_ids = Enquiry.objects.filter(
                    assigned_counsellor=request.user,
                    assigned_telecaller__isnull=False,
                ).values_list("assigned_telecaller_id", flat=True)
                telecallers = telecallers.filter(Q(pk__in=my_tc_ids) | Q(pk=request.user.pk)).distinct()
            else:
                telecallers = telecallers.filter(pk=request.user.pk)

        daily_stats = telecallers.annotate(
            total_calls=Count(
                "followuplog",
                filter=Q(followuplog__created_at__date=selected_date),
            ),
            fresh_calls=Count(
                "followuplog",
                filter=Q(followuplog__created_at__date=selected_date, followuplog__is_followup=False),
            ),
            followups_taken=Count(
                "followuplog",
                filter=Q(followuplog__created_at__date=selected_date, followuplog__is_followup=True),
            ),
            visits_confirmed=Count(
                "followuplog",
                filter=Q(
                    followuplog__created_at__date=selected_date,
                    followuplog__call_outcome=FollowUpLog.CallOutcome.VISIT_CONFIRMED,
                ),
            ),
        )

        monthly_stats = telecallers.annotate(
            total_calls=Count(
                "followuplog",
                filter=Q(
                    followuplog__created_at__year=selected_month.year,
                    followuplog__created_at__month=selected_month.month,
                ),
            ),
            fresh_calls=Count(
                "followuplog",
                filter=Q(
                    followuplog__created_at__year=selected_month.year,
                    followuplog__created_at__month=selected_month.month,
                    followuplog__is_followup=False,
                ),
            ),
            followups_taken=Count(
                "followuplog",
                filter=Q(
                    followuplog__created_at__year=selected_month.year,
                    followuplog__created_at__month=selected_month.month,
                    followuplog__is_followup=True,
                ),
            ),
            visits_confirmed=Count(
                "followuplog",
                filter=Q(
                    followuplog__created_at__year=selected_month.year,
                    followuplog__created_at__month=selected_month.month,
                    followuplog__call_outcome=FollowUpLog.CallOutcome.VISIT_CONFIRMED,
                ),
            ),
        )

        return render(
            request,
            self.template_name,
            {
                "selected_date": selected_date,
                "selected_month": selected_month,
                "daily_stats": daily_stats,
                "monthly_stats": monthly_stats,
            },
        )

class BulkSendDueFollowUpAlertsView(RoleRequiredMixin, View):
    """Manager-only 1-click bulk WhatsApp alert for all due/overdue enquiry follow-ups."""
    allowed_roles = [RoleChoices.MANAGER]

    def post(self, request):
        if get_provider() != "meta_cloud_api":
            messages.warning(
                request,
                "Bulk WhatsApp send requires WHATSAPP_PROVIDER=meta_cloud_api. "
                "Use the individual 'Ask TeleCaller' buttons in free wa_me mode.",
            )
            return redirect("enquiries:enquiry_list")

        summary = auto_send_due_enquiry_telecaller_updates(
            sent_by=request.user,
            lead_minutes=5,
            include_already_reminded=False,
            force=True,
        )

        if summary["sent"] > 0:
            messages.success(
                request,
                f"Sent {summary['sent']} due follow-up WhatsApp alert(s) to TeleCallers "
                f"(skipped {summary['skipped_already_sent']} already sent, "
                f"{summary['skipped_no_phone']} without TeleCaller phone).",
            )
        elif summary["failed"] > 0:
            messages.error(
                request,
                f"Failed to send {summary['failed']} alert(s). Check WhatsApp Audit Log.",
            )
        else:
            messages.info(request, "No pending due/overdue follow-up alerts to send right now.")

        return redirect("enquiries:enquiry_list")