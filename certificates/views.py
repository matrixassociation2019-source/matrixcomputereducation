from collections import OrderedDict

from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import DetailView, UpdateView

from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices
from exams.models import ExamSession
from students.models import StudentActivity
from whatsapp.models import WhatsAppLog

from .forms import CertificateUpdateForm
from .models import Certificate


class CertificateListView(RoleRequiredMixin, View):
    """
    Dedicated /certificates/ page grouped Session-Wise.
    Includes 1-click Session Bulk Update buttons, individual stage buttons,
    and 1-click WhatsApp pickup notifications with last-sent tracking.
    """
    template_name = "certificates/certificate_list.html"
    allowed_roles = [
        RoleChoices.MANAGER,
        RoleChoices.EXAM_MANAGER,
        RoleChoices.BATCH_MANAGER,
        RoleChoices.TRAINER,
        RoleChoices.COUNSELLOR,
    ]

    def get(self, request):
        status = (request.GET.get("status") or "").strip()
        raw_session = (request.GET.get("session") or "").strip()
        session_id = raw_session if raw_session.isdigit() else ""
        q = (request.GET.get("q") or "").strip()

        base_qs = Certificate.objects.select_related(
            "student_exam__exam_type",
            "student_exam__session__assigned_trainer",
            "student_exam__student_course__student",
            "student_exam__student_course__course",
            "student_exam__student_course__center",
            "given_by",
        )

        # Global KPI counters
        counts = {
            "not_created": base_qs.filter(status=Certificate.Status.NOT_CREATED).count(),
            "created": base_qs.filter(status=Certificate.Status.CREATED).count(),
            "printed": base_qs.filter(status=Certificate.Status.PRINTED).count(),
            "given": base_qs.filter(status=Certificate.Status.GIVEN).count(),
            "remaining": base_qs.exclude(status=Certificate.Status.GIVEN).count(),
        }

        qs = base_qs
        if status == "REMAINING":
            qs = qs.exclude(status=Certificate.Status.GIVEN)
        elif status:
            qs = qs.filter(status=status)

        if session_id:
            qs = qs.filter(student_exam__session_id=int(session_id))
        if q:
            qs = qs.filter(
                Q(student_exam__student_course__student__name__icontains=q)
                | Q(student_exam__student_course__student__mobile_no__icontains=q)
                | Q(certificate_no__icontains=q)
            )

        certs_list = list(qs)

        # Single-query WhatsApp anti-spam lookup for CERTIFICATE_READY notifications
        student_ids = {c.student_exam.student_course.student_id for c in certs_list}
        wa_cert_map = {}
        if student_ids:
            for log in (
                WhatsAppLog.objects.filter(
                    event_code="CERTIFICATE_READY",
                    student_id__in=student_ids,
                )
                .select_related("sent_by")
                .order_by("-sent_at")
            ):
                if log.student_id not in wa_cert_map:
                    sender = (
                        (log.sent_by.get_full_name() or log.sent_by.username)
                        if log.sent_by
                        else "Auto"
                    )
                    wa_cert_map[log.student_id] = (log.sent_at, sender)

        # Group filtered certificates by ExamSession
        session_groups = OrderedDict()
        for cert in certs_list:
            hit = wa_cert_map.get(cert.student_exam.student_course.student_id)
            cert.last_wa_sent_at, cert.last_wa_sent_by = hit if hit else (None, "")

            sess = cert.student_exam.session
            grp = session_groups.setdefault(
                sess.pk,
                {
                    "session": sess,
                    "certs": [],
                    "not_created_count": 0,
                    "created_count": 0,
                    "printed_count": 0,
                    "given_count": 0,
                    "remaining_count": 0,
                },
            )
            grp["certs"].append(cert)
            if cert.status == Certificate.Status.NOT_CREATED:
                grp["not_created_count"] += 1
                grp["remaining_count"] += 1
            elif cert.status == Certificate.Status.CREATED:
                grp["created_count"] += 1
                grp["remaining_count"] += 1
            elif cert.status == Certificate.Status.PRINTED:
                grp["printed_count"] += 1
                grp["remaining_count"] += 1
            elif cert.status == Certificate.Status.GIVEN:
                grp["given_count"] += 1

        return render(
            request,
            self.template_name,
            {
                "counts": counts,
                "session_groups": list(session_groups.values()),
                "sessions": ExamSession.objects.all()[:40],
                "selected_status": status,
                "selected_session": session_id,
                "q": q,
                "can_manage": request.user.is_manager or request.user.is_exam_manager,
            },
        )


class CertificateSessionBulkUpdateView(RoleRequiredMixin, View):
    """1-click session-wide bulk status transitions: Mark All Created / Mark All Printed / Mark All Given."""
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]

    def post(self, request, session_pk):
        session = get_object_or_404(ExamSession, pk=session_pk)
        target = request.POST.get("target_status")
        certs = Certificate.objects.filter(student_exam__session=session).select_related(
            "student_exam__student_course__student", "student_exam__student_course__course"
        )

        updated = 0
        today = timezone.localdate()

        if target == Certificate.Status.CREATED:
            targets = certs.filter(status=Certificate.Status.NOT_CREATED)
            for c in targets:
                c.status = Certificate.Status.CREATED
                c.created_in_graphic_date = today
                c.save()
                updated += 1

        elif target == Certificate.Status.PRINTED:
            targets = certs.filter(status__in=[Certificate.Status.NOT_CREATED, Certificate.Status.CREATED])
            for c in targets:
                c.status = Certificate.Status.PRINTED
                c.printed_date = today
                c.save()
                updated += 1

        elif target == Certificate.Status.GIVEN:
            targets = certs.exclude(status=Certificate.Status.GIVEN)
            for c in targets:
                c.status = Certificate.Status.GIVEN
                c.given_date = today
                c.given_by = request.user
                c.save()
                StudentActivity.objects.create(
                    student=c.student_exam.student_course.student,
                    actor=request.user,
                    event_type=StudentActivity.EventType.STATUS_CHANGED,
                    title=f"Certificate Given: {c.certificate_no}",
                    detail=f"Course: {c.student_exam.student_course.course.name} (Bulk session handover)",
                )
                updated += 1

        if updated:
            messages.success(
                request,
                f"Updated {updated} certificate(s) in '{session.title}' to {dict(Certificate.Status.choices).get(target)}.",
            )
        else:
            messages.info(request, "No certificates in this session needed updating for that stage.")

        return redirect(request.POST.get("next") or "certificates:certificate_list")


class CertificateQuickStatusView(RoleRequiredMixin, View):
    """1-click individual student certificate status update button."""
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]

    def post(self, request, pk):
        cert = get_object_or_404(
            Certificate.objects.select_related(
                "student_exam__student_course__student", "student_exam__student_course__course"
            ),
            pk=pk,
        )
        target = request.POST.get("target_status")
        valid_statuses = {choice[0] for choice in Certificate.Status.choices}
        if target in valid_statuses:
            cert.status = target
            if target == Certificate.Status.GIVEN:
                cert.given_by = request.user
                cert.given_date = timezone.localdate()
            cert.save()

            if target == Certificate.Status.GIVEN:
                StudentActivity.objects.create(
                    student=cert.student_exam.student_course.student,
                    actor=request.user,
                    event_type=StudentActivity.EventType.STATUS_CHANGED,
                    title=f"Certificate Given: {cert.certificate_no}",
                    detail=f"Course: {cert.student_exam.student_course.course.name}",
                )
            messages.success(
                request,
                f"{cert.student_exam.student_course.student.name}: Certificate marked as {cert.get_status_display()}.",
            )
        return redirect(request.POST.get("next") or "certificates:certificate_list")


class CertificateUpdateView(RoleRequiredMixin, UpdateView):
    """Detailed edit form (collector note, dates, or reverting a status)."""
    model = Certificate
    form_class = CertificateUpdateForm
    template_name = "certificates/certificate_edit_form.html"
    success_url = reverse_lazy("certificates:certificate_list")
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]

    def form_valid(self, form):
        cert = form.save(commit=False)
        if cert.status == Certificate.Status.GIVEN and not cert.given_by:
            cert.given_by = self.request.user
        cert.save()
        messages.success(self.request, f"Updated certificate {cert.certificate_no}.")
        return redirect(self.request.GET.get("next") or "certificates:certificate_list")


class CertificatePrintView(RoleRequiredMixin, DetailView):
    model = Certificate
    template_name = "certificates/certificate_print.html"
    context_object_name = "certificate"
    allowed_roles = [
        RoleChoices.MANAGER,
        RoleChoices.EXAM_MANAGER,
        RoleChoices.BATCH_MANAGER,
        RoleChoices.COUNSELLOR,
        RoleChoices.TRAINER,
    ]

    def get_queryset(self):
        qs = Certificate.objects.select_related(
            "student_exam__exam_type",
            "student_exam__student_course__student",
            "student_exam__student_course__course",
        )
        user = self.request.user
        if user.is_manager or user.is_exam_manager or user.is_batch_manager:
            return qs
        filters = Q()
        if user.is_counsellor:
            filters |= Q(student_exam__student_course__student__counsellor=user)
        if user.is_trainer:
            filters |= Q(student_exam__student_course__trainer=user) | Q(student_exam__session__assigned_trainer=user)
        return qs.filter(filters).distinct()