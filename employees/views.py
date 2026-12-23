from datetime import datetime
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.db import transaction
from django.db.models import Count, ProtectedError, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices, User
from attendance.models import Attendance, StaffShift, StaffTimeLog
from centers.models import Center
from enquiries.models import Enquiry, FollowUpLog, LeadImportBatch
from exams.models import ExamSession, StudentExam, TrainerFeeHandover
from reports.utils import get_installment_meta, get_student_fee_totals
from students.models import (
    BatchTransferRequest,
    CourseExtensionRequest,
    Installment,
    InstallmentSchedule,
    Student,
    StudentActivity,
    StudentCourse,
)
from whatsapp.models import WhatsAppLog

from .forms import (
    EmployeeCreateForm,
    EmployeePasswordResetForm,
    EmployeeUpdateForm,
    StaffShiftForm,
    StaffShiftFormSet,
    get_role_choices,
)
from .models import Employee


def _format_form_errors(form) -> str:
    """Formats Django form errors cleanly without raw '* ' bullet prefixes."""
    parts = []
    for field_name, errs in form.errors.items():
        if field_name == "__all__":
            parts.extend(errs)
        else:
            field = form.fields.get(field_name)
            label = (field.label if field and field.label else field_name.replace("_", " ").title())
            parts.append(f"{label}: {' '.join(errs)}")
    return " | ".join(parts)


def _sync_shift_centers(emp: Employee):
    """Ensures every active shift's center is linked in emp.assigned_centers."""
    shift_center_ids = list(
        StaffShift.objects.filter(staff=emp.user, is_active=True, center__isnull=False)
        .values_list("center_id", flat=True)
        .distinct()
    )
    if shift_center_ids:
        emp.assigned_centers.add(*shift_center_ids)


def _get_linked_record_blockers(user: User) -> list[tuple[str, int]]:
    """
    Checks all operational & audit records tied to this user.
    If any exist, permanent delete is blocked and Manager is guided to Deactivate instead.
    """
    checks = [
        (
            "Students (Counsellor / Referrer)",
            Student.objects.filter(Q(counsellor=user) | Q(referred_by_trainer=user)).count(),
        ),
        ("Assigned Courses (as Trainer)", StudentCourse.objects.filter(trainer=user).count()),
        (
            "Enquiries (Counsellor / TeleCaller / Referrer / Creator)",
            Enquiry.objects.filter(
                Q(assigned_counsellor=user)
                | Q(assigned_telecaller=user)
                | Q(referred_by_trainer=user)
                | Q(created_by=user)
            ).count(),
        ),
        ("Enquiry Follow-Up Call Logs", FollowUpLog.objects.filter(actor=user).count()),
        (
            "Bulk Lead Import Batches",
            LeadImportBatch.objects.filter(
                Q(uploaded_by=user) | Q(assigned_counsellor=user) | Q(assigned_telecaller=user)
            ).count(),
        ),
        ("Fee Installments Collected", Installment.objects.filter(collected_by=user).count()),
        ("Student Activity Audit Logs", StudentActivity.objects.filter(actor=user).count()),
        (
            "Course Extension Requests",
            CourseExtensionRequest.objects.filter(Q(requested_by=user) | Q(reviewed_by=user)).count(),
        ),
        (
            "Batch Transfer Requests",
            BatchTransferRequest.objects.filter(
                Q(requested_by=user) | Q(reviewed_by=user) | Q(from_trainer=user) | Q(to_trainer=user)
            ).count(),
        ),
        ("Exam Sessions Conducted", ExamSession.objects.filter(assigned_trainer=user).count()),
        (
            "Exam Fee / Registration / Grading Records",
            StudentExam.objects.filter(
                Q(fee_collected_by=user) | Q(registered_by=user) | Q(marks_entered_by=user) | Q(evaluated_by=user)
            ).count(),
        ),
        (
            "Trainer ₹250 Fee Handovers",
            TrainerFeeHandover.objects.filter(Q(trainer=user) | Q(received_by=user)).count(),
        ),
        ("Student Attendance Records Marked", Attendance.objects.filter(marked_by=user).count()),
        ("Staff Duty Punch Logs", StaffTimeLog.objects.filter(staff=user).count()),
        (
            "WhatsApp Logs",
            WhatsAppLog.objects.filter(Q(sent_by=user) | Q(target_user=user)).count(),
        ),
    ]
    return [(label, cnt) for label, cnt in checks if cnt > 0]


class EmployeeListView(RoleRequiredMixin, View):
    """Manager-only Employee Directory with Role, Center, Status, and Search filters."""
    template_name = "employees/employee_list.html"
    allowed_roles = [RoleChoices.MANAGER]

    def get(self, request):
        # Ensure any existing User accounts (e.g., created via admin/createsuperuser) have a profile row
        missing_users = User.objects.filter(employee_profile__isnull=True)
        for u in missing_users:
            Employee.objects.get_or_create(user=u)

        role_filter = (request.GET.get("role") or "").strip()
        center_id = (request.GET.get("center") or "").strip()
        status_filter = (request.GET.get("status") or "active").strip()
        if status_filter not in ("active", "inactive", "all"):
            status_filter = "active"
        q = (request.GET.get("q") or "").strip()

        base_qs = Employee.objects.select_related("user", "primary_center").prefetch_related(
            "user__groups", "assigned_centers", "user__shifts__center"
        )

        kpis = {
            "total": base_qs.count(),
            "active": base_qs.filter(user__is_active=True).count(),
            "inactive": base_qs.filter(user__is_active=False).count(),
            "trainers": base_qs.filter(user__is_active=True, user__groups__name=RoleChoices.TRAINER).distinct().count(),
            "counsellors": base_qs.filter(user__is_active=True, user__groups__name=RoleChoices.COUNSELLOR).distinct().count(),
        }

        qs = base_qs
        if status_filter == "active":
            qs = qs.filter(user__is_active=True)
        elif status_filter == "inactive":
            qs = qs.filter(user__is_active=False)

        if role_filter:
            qs = qs.filter(user__groups__name=role_filter)

        if center_id.isdigit():
            cid = int(center_id)
            qs = qs.filter(Q(primary_center_id=cid) | Q(assigned_centers__id=cid))
        else:
            center_id = ""

        if q:
            qs = qs.filter(
                Q(employee_code__icontains=q)
                | Q(user__username__icontains=q)
                | Q(user__first_name__icontains=q)
                | Q(user__last_name__icontains=q)
                | Q(mobile_no__icontains=q)
                | Q(designation__icontains=q)
            )

        return render(
            request,
            self.template_name,
            {
                "employees": qs.distinct(),
                "kpis": kpis,
                "role_choices": get_role_choices(),
                "centers": Center.objects.filter(is_active=True).order_by("name"),
                "selected_role": role_filter,
                "selected_center": center_id,
                "selected_status": status_filter,
                "q": q,
            },
        )


class EmployeeCreateView(RoleRequiredMixin, View):
    template_name = "employees/employee_form.html"
    allowed_roles = [RoleChoices.MANAGER]

    def get(self, request):
        return render(
            request,
            self.template_name,
            {
                "form": EmployeeCreateForm(),
                "shift_formset": StaffShiftFormSet(prefix="shifts"),
                "is_edit": False,
            },
        )

    def post(self, request):
        form = EmployeeCreateForm(request.POST)
        shift_formset = StaffShiftFormSet(request.POST, prefix="shifts")

        form_valid = form.is_valid()
        shifts_valid = shift_formset.is_valid()
        if form_valid and shifts_valid:
            with transaction.atomic():
                emp = form.save()
                shift_formset.instance = emp.user
                shift_formset.save()
                _sync_shift_centers(emp)
            messages.success(
                request,
                f"Created employee {emp.full_name} ({emp.employee_code}) with shifts & centers.",
            )
            return redirect("employees:employee_detail", pk=emp.pk)

        messages.error(request, "Could not create employee. Please check the highlighted fields below.")
        return render(
            request,
            self.template_name,
            {"form": form, "shift_formset": shift_formset, "is_edit": False},
        )


class EmployeeDetailView(RoleRequiredMixin, View):
    """
    All-in-One Role-Aware Employee Profile:
    - HR Details, Roles, Login Status, and Quick Password Reset
    - Duty Shifts (StaffShift) & Monthly Attendance Logs (StaffTimeLog)
    - Trainer Panel (Students, Pass Rate, ₹250 Settlement)
    - Counsellor Panel (Admissions, Collections, Pending Receivables, Overdue)
    - Exam Sessions Panel (Upcoming / Conducted Sessions)
    """
    template_name = "employees/employee_detail.html"
    allowed_roles = [RoleChoices.MANAGER]

    def get(self, request, pk):
        emp = get_object_or_404(
            Employee.objects.select_related("user", "primary_center").prefetch_related(
                "user__groups", "assigned_centers"
            ),
            pk=pk,
        )
        u = emp.user
        today = timezone.localdate()
        month_start = today.replace(day=1)

        # 1. Duty Shifts & Monthly Attendance Logs (All Staff)
        shifts = list(
            StaffShift.objects.filter(staff=u, is_active=True).select_related("center").order_by("start_time")
        )
        month_logs = list(
            StaffTimeLog.objects.filter(staff=u, date__gte=month_start, date__lte=today)
            .select_related("center")
            .order_by("-date", "-in_time")
        )
        total_month_mins = sum(log.duration_minutes for log in month_logs)
        hrs, rem = divmod(total_month_mins, 60)

        total_late_mins = sum(log.late_minutes for log in month_logs)
        late_hrs, late_rem = divmod(total_late_mins, 60)
        late_days = len({log.date for log in month_logs if log.late_minutes > 0})

        present_dates = {
            log.date for log in month_logs
            if log.status in (StaffTimeLog.Status.PRESENT, StaffTimeLog.Status.HALF_DAY)
        }
        leave_absent_dates = {
            log.date for log in month_logs
            if log.status in (StaffTimeLog.Status.LEAVE, StaffTimeLog.Status.ABSENT)
        } - present_dates

        duty_summary = {
            "days_present": len(present_dates),
            "days_leave_absent": len(leave_absent_dates),
            "total_hours_display": f"{hrs}h {rem}m" if hrs else f"{rem}m",
            "total_late_minutes": total_late_mins,
            "total_late_display": f"{late_hrs}h {late_rem}m" if late_hrs else f"{late_rem}m",
            "late_days": late_days,
            "grace_minutes": StaffTimeLog.LATE_GRACE_MINUTES,
            "recent_logs": list(
                StaffTimeLog.objects.filter(staff=u).select_related("center").order_by("-date", "-in_time")[:12]
            ),
        }

        # 2. Trainer Panel (shown if Trainer role OR has assigned courses/fee collections)
        trainer_panel = self._build_trainer_panel(u)

        # 3. Counsellor Panel (shown if Counsellor role OR has assigned students)
        counsellor_panel = self._build_counsellor_panel(u, today, month_start)

        # 4. Exam Sessions Panel (shown if Exam Manager/Trainer OR assigned to sessions)
        exam_sessions = list(
            ExamSession.objects.filter(assigned_trainer=u)
            .annotate(reg_count=Count("student_exams", filter=~Q(student_exams__status=StudentExam.Status.CANCELLED)))
            .order_by("-exam_date", "-start_time")[:8]
        )

        blockers = _get_linked_record_blockers(u)

        return render(
            request,
            self.template_name,
            {
                "emp": emp,
                "today": today,
                "shifts": shifts,
                "duty_summary": duty_summary,
                "trainer_panel": trainer_panel,
                "counsellor_panel": counsellor_panel,
                "exam_sessions": exam_sessions,
                "pwd_form": EmployeePasswordResetForm(),
                "can_hard_delete": (len(blockers) == 0 and u.pk != request.user.pk),
                "is_self": (u.pk == request.user.pk),
                "shift_form": StaffShiftForm(),
            },
        )

    def _build_trainer_panel(self, u):
        sc_qs = StudentCourse.objects.filter(trainer=u).select_related("student", "course", "batch", "center")
        taken = (
            StudentExam.objects.filter(
                exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER,
                fee_collected_by=u,
            )
            .exclude(status=StudentExam.Status.CANCELLED)
            .aggregate(total=Sum("exam_fee"))["total"]
            or Decimal("0.00")
        )
        given = TrainerFeeHandover.objects.filter(trainer=u).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

        has_trainer_role = getattr(u, "is_trainer", False)
        if not has_trainer_role and not sc_qs.exists() and taken == 0 and given == 0:
            return None

        active_courses = list(sc_qs.filter(status="ACTIVE").order_by("student__name"))
        completed_count = sc_qs.filter(status="COMPLETED").count()
        overdue_count = sum(1 for sc in active_courses if getattr(sc, "is_overdue", False))

        graded_qs = StudentExam.objects.filter(
            Q(student_course__trainer=u) | Q(session__assigned_trainer=u),
            status=StudentExam.Status.COMPLETED,
        ).distinct()
        passed = graded_qs.filter(is_passed=True).count()
        total_graded = graded_qs.count()
        pass_rate = round((passed / total_graded) * 100, 1) if total_graded else None

        return {
            "active_count": len(active_courses),
            "completed_count": completed_count,
            "overdue_count": overdue_count,
            "exams_passed": passed,
            "exams_total": total_graded,
            "pass_rate": pass_rate,
            "fee_taken": taken,
            "fee_given": given,
            "fee_pending": taken - given,
            "active_courses": active_courses[:12],
        }

    def _build_counsellor_panel(self, u, today, month_start):
        students_qs = Student.objects.filter(counsellor=u).order_by("-id")
        has_counsellor_role = getattr(u, "is_counsellor", False)
        if not has_counsellor_role and not students_qs.exists():
            return None

        active_students = list(students_qs.filter(status="ACTIVE"))
        total_billed = Decimal("0.00")
        total_paid = Decimal("0.00")
        pending_receivables = Decimal("0.00")

        for s in students_qs:
            tf, pf, rf = get_student_fee_totals(s)
            total_billed += tf
            total_paid += pf
            if s.status == "ACTIVE" and rf > 0:
                pending_receivables += rf

        meta = get_installment_meta(Installment)
        inst_qs = Installment.objects.filter(student__counsellor=u)
        if meta["date_lookup"]:
            inst_qs = inst_qs.filter(**{f"{meta['date_lookup']}__gte": month_start, f"{meta['date_lookup']}__lte": today})
        collected_month = inst_qs.aggregate(total=Sum(meta["amount_field"]))["total"] or Decimal("0.00")

        overdue_agg = (
            InstallmentSchedule.objects.exclude(status__in=["PAID", "CANCELLED"])
            .filter(student__counsellor=u, student__status="ACTIVE", due_date__lt=today)
            .aggregate(total=Sum("amount"), count=Count("id"))
        )

        recovery_pct = round(float(total_paid / total_billed) * 100, 1) if total_billed > 0 else 0.0

        return {
            "total_students": students_qs.count(),
            "active_students": len(active_students),
            "collected_month": collected_month,
            "pending_receivables": pending_receivables,
            "overdue_count": overdue_agg["count"] or 0,
            "overdue_amount": overdue_agg["total"] or Decimal("0.00"),
            "recovery_pct": recovery_pct,
            "recent_students": list(students_qs[:10]),
        }


class EmployeeUpdateView(RoleRequiredMixin, View):
    template_name = "employees/employee_form.html"
    allowed_roles = [RoleChoices.MANAGER]

    def get(self, request, pk):
        emp = get_object_or_404(Employee.objects.select_related("user"), pk=pk)
        return render(
            request,
            self.template_name,
            {
                "form": EmployeeUpdateForm(instance=emp),
                "shift_formset": StaffShiftFormSet(instance=emp.user, prefix="shifts"),
                "emp": emp,
                "is_edit": True,
            },
        )

    def post(self, request, pk):
        emp = get_object_or_404(Employee.objects.select_related("user"), pk=pk)
        form = EmployeeUpdateForm(request.POST, instance=emp)
        shift_formset = StaffShiftFormSet(request.POST, instance=emp.user, prefix="shifts")

        form_valid = form.is_valid()
        shifts_valid = shift_formset.is_valid()

        if form_valid and emp.user_id == request.user.pk:
            selected_roles = form.cleaned_data.get("roles") or []
            if RoleChoices.MANAGER not in selected_roles:
                form.add_error("roles", "You cannot remove the Manager role from your own account.")
                form_valid = False

        if form_valid and shifts_valid:
            with transaction.atomic():
                emp = form.save()
                shift_formset.save()
                _sync_shift_centers(emp)
            messages.success(request, f"Updated profile, centers, and shifts for {emp.full_name}.")
            return redirect("employees:employee_detail", pk=emp.pk)

        messages.error(request, "Could not save changes. Please check the highlighted fields below.")
        return render(
            request,
            self.template_name,
            {"form": form, "shift_formset": shift_formset, "emp": emp, "is_edit": True},
        )


class EmployeeToggleActiveView(RoleRequiredMixin, View):
    """Safely Deactivates (Relieves) or Reactivates an employee without losing historical MIS records."""
    allowed_roles = [RoleChoices.MANAGER]

    def post(self, request, pk):
        emp = get_object_or_404(Employee.objects.select_related("user"), pk=pk)
        u = emp.user

        if u.pk == request.user.pk:
            messages.error(request, "You cannot deactivate your own active Manager account.")
            return redirect("employees:employee_detail", pk=emp.pk)

        if u.is_active:
            raw_date = (request.POST.get("relieving_date") or "").strip()
            try:
                relieving_date = datetime.strptime(raw_date, "%Y-%m-%d").date() if raw_date else timezone.localdate()
            except ValueError:
                relieving_date = timezone.localdate()

            with transaction.atomic():
                u.is_active = False
                u.save(update_fields=["is_active"])
                emp.relieving_date = relieving_date
                emp.save(update_fields=["relieving_date"])
            messages.warning(
                request,
                f"Deactivated {emp.full_name}. Login disabled and historical records preserved.",
            )
        else:
            with transaction.atomic():
                u.is_active = True
                u.save(update_fields=["is_active"])
                emp.relieving_date = None
                emp.save(update_fields=["relieving_date"])
            messages.success(request, f"Reactivated {emp.full_name}. Login access restored.")

        return redirect("employees:employee_detail", pk=emp.pk)


class EmployeePasswordResetView(RoleRequiredMixin, View):
    """Allows Manager to reset a staff member's login password from their Employee profile."""
    allowed_roles = [RoleChoices.MANAGER]

    def post(self, request, pk):
        emp = get_object_or_404(Employee.objects.select_related("user"), pk=pk)
        form = EmployeePasswordResetForm(request.POST)
        if form.is_valid():
            emp.user.set_password(form.cleaned_data["new_password"])
            emp.user.save(update_fields=["password"])
            if emp.user_id == request.user.pk:
                update_session_auth_hash(request, emp.user)
            messages.success(request, f"Password updated for {emp.full_name} ({emp.user.username}).")
        else:
            for err_list in form.errors.values():
                for err in err_list:
                    messages.error(request, err)
        return redirect("employees:employee_detail", pk=emp.pk)


class EmployeeDeleteView(RoleRequiredMixin, View):
    """
    Safe Hard Delete:
    - Blocks self-deletion.
    - Checks all linked operational & audit records (students, enquiries, approvals, exams, attendance, logs).
    - If any exist, blocks hard delete and offers 1-click Deactivate instead.
    """
    template_name = "employees/employee_confirm_delete.html"
    allowed_roles = [RoleChoices.MANAGER]

    def get(self, request, pk):
        emp = get_object_or_404(Employee.objects.select_related("user"), pk=pk)
        blockers = _get_linked_record_blockers(emp.user)
        return render(
            request,
            self.template_name,
            {
                "emp": emp,
                "blockers": blockers,
                "is_self": emp.user_id == request.user.pk,
                "can_delete": (len(blockers) == 0 and emp.user_id != request.user.pk),
            },
        )

    def post(self, request, pk):
        emp = get_object_or_404(Employee.objects.select_related("user"), pk=pk)
        u = emp.user

        if u.pk == request.user.pk:
            messages.error(request, "You cannot delete your own account.")
            return redirect("employees:employee_detail", pk=emp.pk)

        blockers = _get_linked_record_blockers(u)
        if blockers:
            messages.error(
                request,
                f"Cannot permanently delete {emp.full_name} because historical MIS records exist. Deactivate them instead.",
            )
            return redirect("employees:employee_delete", pk=emp.pk)

        full_name = emp.full_name
        try:
            with transaction.atomic():
                # Deleting User cascades to Employee cleanly
                u.delete()
            messages.success(request, f"Permanently deleted employee '{full_name}'.")
            return redirect("employees:employee_list")
        except ProtectedError:
            messages.error(
                request,
                f"{full_name} is still referenced by protected MIS records. Please Deactivate instead.",
            )
            return redirect("employees:employee_detail", pk=emp.pk)


class EmployeeShiftCreateView(RoleRequiredMixin, View):
    """Quickly add a new shift slot directly from the Employee Profile page."""
    allowed_roles = [RoleChoices.MANAGER]

    def post(self, request, pk):
        emp = get_object_or_404(Employee.objects.select_related("user"), pk=pk)
        form = StaffShiftForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                shift = form.save(commit=False)
                shift.staff = emp.user
                shift.save()
                if shift.center and not emp.assigned_centers.filter(pk=shift.center_id).exists():
                    emp.assigned_centers.add(shift.center)
            messages.success(
                request,
                f"Added shift '{shift.shift_label}' ({shift.start_time.strftime('%I:%M %p')}–{shift.end_time.strftime('%I:%M %p')}).",
            )
        else:
            messages.error(request, f"Could not add shift: {_format_form_errors(form)}")
        return redirect("employees:employee_detail", pk=emp.pk)


class EmployeeShiftDeleteView(RoleRequiredMixin, View):
    """Remove a shift slot from the Employee Profile page."""
    allowed_roles = [RoleChoices.MANAGER]

    def post(self, request, pk, shift_pk):
        emp = get_object_or_404(Employee.objects.select_related("user"), pk=pk)
        shift = get_object_or_404(StaffShift, pk=shift_pk, staff=emp.user)
        label = shift.shift_label
        shift.delete()
        messages.info(request, f"Removed shift '{label}' from {emp.full_name}.")
        return redirect("employees:employee_detail", pk=emp.pk)