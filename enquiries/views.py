import csv
import io
from datetime import datetime
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.db.models import Count, Q
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView
from accounts.mixins import ManagerOnlyDeleteMixin, OwnRecordsQuerysetMixin, RoleRequiredMixin
from accounts.models import RoleChoices, User
from .forms import BulkLeadUploadForm, EnquiryForm, FollowUpLogForm, ManagerReassignForm, InstitutionForm
from .models import Enquiry, FollowUpLog, LeadImportBatch, normalize_mobile, Institution



class EnquiryListView(OwnRecordsQuerysetMixin, ListView):
    model = Enquiry
    template_name = "enquiries/enquiry_list.html"
    context_object_name = "enquiries"
    owner_lookup_map = {
        RoleChoices.COUNSELLOR: "assigned_counsellor",
        RoleChoices.TELECALLER: "assigned_telecaller",
    }

    def get_queryset(self):
        return super().get_queryset().select_related(
            "assigned_counsellor", "assigned_telecaller", "preferred_center", "preferred_batch", "online_platform", "institution", "referred_by_trainer",
        ).prefetch_related("interested_courses")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        now = timezone.now()
        qs = self.get_queryset()
        context["due_followups"] = qs.filter(next_followup_at__lte=now).exclude(
            status__in=[Enquiry.Status.CONVERTED, Enquiry.Status.NOT_INTERESTED]
        )
        context["fresh_leads"] = qs.filter(status=Enquiry.Status.NEW)
        context["reassign_form"] = ManagerReassignForm() if self.request.user.is_manager else None
        return context


class EnquiryDetailView(OwnRecordsQuerysetMixin, DetailView):
    model = Enquiry
    template_name = "enquiries/enquiry_detail.html"
    context_object_name = "enquiry"
    owner_lookup_map = {
        RoleChoices.COUNSELLOR: "assigned_counsellor",
        RoleChoices.TELECALLER: "assigned_telecaller",
    }

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["followup_form"] = FollowUpLogForm()
        context["logs"] = self.object.followup_logs.select_related("actor")
        return context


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
        return super().form_valid(form)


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


class EnquiryDeleteView(ManagerOnlyDeleteMixin, DeleteView):
    model = Enquiry
    template_name = "enquiries/confirm_delete.html"
    success_url = reverse_lazy("enquiries:enquiry_list")


class LogFollowUpView(OwnRecordsQuerysetMixin, View):
    """1-click call logging for TeleCallers, Counsellors, and Managers."""
    owner_lookup_map = {
        RoleChoices.COUNSELLOR: "assigned_counsellor",
        RoleChoices.TELECALLER: "assigned_telecaller",
    }

    def get_queryset(self):
        return Enquiry.objects.all()

    def post(self, request, pk):
        enquiry = get_object_or_404(self.get_queryset(), pk=pk)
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
            institution = form.cleaned_data.get("institution")
            online_platform = form.cleaned_data.get("online_platform")
            counsellor = (
                request.user
                if (request.user.is_counsellor and not request.user.is_manager)
                else form.cleaned_data.get("assigned_counsellor")
            )

            decoded = csv_file.read().decode("utf-8-sig")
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
                        source=Enquiry.Source.BULK_IMPORT,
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
            if form.cleaned_data.get("assigned_counsellor"):
                updates["assigned_counsellor"] = form.cleaned_data["assigned_counsellor"]
            if form.cleaned_data.get("assigned_telecaller"):
                updates["assigned_telecaller"] = form.cleaned_data["assigned_telecaller"]

            if updates:
                count = Enquiry.objects.filter(pk__in=enquiry_ids).update(**updates)
                messages.success(request, f"Reassigned {count} enquiries successfully.")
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

        # Optional filters from query params (?date=2026-12-12&month=2026-12)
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

        # Scope users: Managers see all TeleCallers; TeleCallers see only themselves
        telecallers = User.objects.filter(groups__name=RoleChoices.TELECALLER, is_active=True).distinct()
        if not request.user.is_manager:
            telecallers = telecallers.filter(pk=request.user.pk)

        # Daily Stats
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

        # Monthly Stats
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