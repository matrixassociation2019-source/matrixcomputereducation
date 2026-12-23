from datetime import datetime, timedelta
from decimal import Decimal

from django.apps import apps
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, Q, Sum
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.views.generic import TemplateView

from attendance.models import Attendance, StaffShift, StaffTimeLog
from centers.models import Center
from certificates.models import Certificate
from courses.models import Course
from employees.models import Employee
from exams.models import ExamSession, StudentExam, TrainerFeeHandover
from reports.utils import get_installment_meta
from whatsapp.models import WhatsAppLog
from accounts.mixins import RoleRequiredMixin
from accounts.models import FeeChangeRequest, RoleChoices, User
from students.models import (
    BatchTransferRequest,
    CourseExtensionRequest,
    Installment,
    InstallmentSchedule,
    Student,
    StudentCourse,
)

def _safe_url(*url_names, query=""):
    """Resolves the first matching Django URL name, returning '' if none exist."""
    for name in url_names:
        try:
            url = reverse(name)
            return f"{url}?{query}" if query else url
        except NoReverseMatch:
            continue
    return ""


def _safe_pending_model_count(app_label, model_name, status_values=("PENDING",)):
    """Counts pending records on optional workflow models without raising ImportError."""
    try:
        model = apps.get_model(app_label, model_name)
    except LookupError:
        return 0
    if not any(f.name == "status" for f in model._meta.get_fields()):
        return 0
    return model.objects.filter(status__in=status_values).count()


class DashboardView(LoginRequiredMixin, TemplateView):
    """
    Role-aware 4-zone Command Center:
    - Zone 1: Greeting, today's date, Duty Check-In/Out, and top quick actions
    - Zone 2: Today's Pulse (4 clickable live KPI cards)
    - Zone 3: Needs Attention Today (merged attendance, cash watchlist, approvals, exam/cert desk)
    - Zone 4: Live Workspace Modules grid
    """
    template_name = "dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        today = timezone.localdate()
        is_sunday = today.weekday() == 6

        is_manager = getattr(user, "is_manager", False)
        is_counsellor = getattr(user, "is_counsellor", False)
        is_trainer = getattr(user, "is_trainer", False)
        is_exam_manager = getattr(user, "is_exam_manager", False)
        is_batch_manager = getattr(user, "is_batch_manager", False)
        is_course_manager = getattr(user, "is_course_manager", False)
        is_telecaller = getattr(user, "is_telecaller", False)

        # Zone 1: Duty Check-In Strip (with smart primary/shift center auto-selection) & Quick Actions
        my_punch = self._build_my_punch(user, today)
        quick_actions = self._build_quick_actions(
            is_manager, is_counsellor, is_trainer, is_exam_manager, is_batch_manager
        )

        # Core Live Metrics (Scoped by Role)
        att_summary = (
            self._build_attendance_today(user, today, is_manager, is_batch_manager)
            if (is_manager or is_trainer or is_batch_manager)
            else None
        )
        finance_today = (
            self._build_finance_today(user, today, is_manager)
            if (is_manager or is_counsellor)
            else None
        )
        course_alerts = (
            self._build_course_and_approval_alerts(
                user, is_manager, is_counsellor, is_trainer, is_course_manager, is_batch_manager
            )
            if (is_manager or is_counsellor or is_trainer or is_course_manager or is_batch_manager)
            else None
        )
        exam_cert_desk = (
            self._build_exam_and_cert_desk(user, today, is_manager, is_exam_manager, is_trainer)
            if (is_manager or is_exam_manager or is_trainer)
            else None
        )

        # Zone 2: Today's Pulse (4 Live Clickable KPI Cards)
        pulse_kpis = self._build_pulse_kpis(
            user=user,
            is_sunday=is_sunday,
            is_manager=is_manager,
            is_counsellor=is_counsellor,
            is_trainer=is_trainer,
            is_exam_manager=is_exam_manager,
            is_batch_manager=is_batch_manager,
            is_course_manager=is_course_manager,
            att_summary=att_summary,
            finance_today=finance_today,
            course_alerts=course_alerts,
            exam_cert_desk=exam_cert_desk,
        )

        # Zone 4: Live Workspace Modules Grid
        workspace_cards = self._build_workspace_cards(
            user=user,
            is_manager=is_manager,
            is_counsellor=is_counsellor,
            is_trainer=is_trainer,
            is_exam_manager=is_exam_manager,
            is_batch_manager=is_batch_manager,
            is_course_manager=is_course_manager,
            is_telecaller=is_telecaller,
            course_alerts=course_alerts,
            exam_cert_desk=exam_cert_desk,
        )

        context.update({
            "today": today,
            "is_sunday": is_sunday,
            "is_manager": is_manager,
            "my_punch": my_punch,
            "quick_actions": quick_actions,
            "pulse_kpis": pulse_kpis,
            "att_summary": att_summary,
            "finance_today": finance_today,
            "course_alerts": course_alerts,
            "exam_cert_desk": exam_cert_desk,
            "workspace_cards": workspace_cards,
            "urls": {
                "staff_punch": _safe_url("attendance:staff_punch"),
                "take_attendance": _safe_url(
                    "attendance:take_attendance",
                    "attendance:roll_call",
                    "attendance:mark_attendance",
                ),
                "reports_hub": _safe_url("reports:hub"),
                "reports_finance": _safe_url("reports:finance"),
                "reports_overdue": _safe_url("reports:overdue"),
                "reports_attendance": _safe_url("reports:attendance_monitor"),
                "fee_settlement": _safe_url("exams:fee_settlement"),
                "course_tracker": _safe_url("students:course_tracker"),
                "extension_list": _safe_url("students:extension_list"),
                "batch_transfer_list": _safe_url("students:batch_transfer_list", query="status=PENDING"),
                "fee_change_list": _safe_url(
                    "students:fee_change_list",
                    "students:fee_change_requests",
                    "students:fee_request_list",
                ),
                "manager_actions": _safe_url("manager_actions", "dashboard:manager_actions"),
                "exams_list": _safe_url("exams:session_list"),
                "certificates_list": _safe_url("certificates:certificate_list"),
            },
        })
        return context

    def _build_my_punch(self, user, today):
        now_time = timezone.localtime().time()
        sessions = list(
            StaffTimeLog.objects.filter(staff=user, date=today)
            .select_related("center")
            .order_by("in_time")
        )
        open_session = next((s for s in reversed(sessions) if s.in_time and not s.out_time), None)
        total_mins = sum(s.duration_minutes for s in sessions)
        hrs, rem = divmod(total_mins, 60)
        total_display = f"{hrs}h {rem}m" if hrs else f"{rem}m"

        # 1. Gather employee's active centers (primary_center -> assigned_centers -> active shift centers)
        emp = (
            Employee.objects.filter(user=user)
            .select_related("primary_center")
            .prefetch_related("assigned_centers")
            .first()
        )
        active_shifts = list(
            StaffShift.objects.filter(staff=user, is_active=True)
            .select_related("center")
            .order_by("start_time")
        )

        centers = []
        seen_ids = set()

        def _add_center(center_obj):
            if center_obj and getattr(center_obj, "is_active", True) and center_obj.pk not in seen_ids:
                seen_ids.add(center_obj.pk)
                centers.append(center_obj)

        if emp:
            _add_center(emp.primary_center)
            for c in emp.assigned_centers.filter(is_active=True).order_by("name"):
                _add_center(c)
        for sh in active_shifts:
            _add_center(sh.center)

        is_restricted_centers = len(centers) > 0
        if not centers:
            centers = list(Center.objects.filter(is_active=True).order_by("name"))

        # 2. Pick best default center: active/upcoming shift center -> primary_center -> single center
        default_center = None
        now_dt = datetime.combine(today, now_time)
        valid_center_ids = {c.pk for c in centers}
        for sh in active_shifts:
            if not sh.center or sh.center_id not in valid_center_ids:
                continue
            start_dt = datetime.combine(today, sh.start_time)
            end_dt = datetime.combine(today, sh.end_time)
            if (start_dt - timedelta(hours=2)) <= now_dt <= end_dt:
                default_center = sh.center
                break

        if not default_center and emp and emp.primary_center and emp.primary_center.is_active:
            default_center = emp.primary_center
        if not default_center and len(centers) == 1:
            default_center = centers[0]

        return {
            "sessions": sessions,
            "open_session": open_session,
            "total_display": total_display,
            "centers": centers,
            "default_center": default_center,
            "show_center_dropdown": len(centers) > 1,
            "allow_blank_center": not is_restricted_centers,
        }

    def _build_quick_actions(self, is_manager, is_counsellor, is_trainer, is_exam_manager, is_batch_manager):
        actions = []
        if is_manager or is_counsellor:
            adm_url = _safe_url("students:student_admit","students:student_create", "students:student_admission", "students:student_add")
            if adm_url:
                actions.append({"label": "+ New Admission", "url": adm_url, "style": "btn-primary"})
        if is_trainer or is_batch_manager:
            att_url = _safe_url("attendance:take_attendance", "attendance:roll_call", "attendance:mark_attendance")
            if att_url:
                actions.append({
                    "label": "Take Attendance",
                    "url": att_url,
                    "style": "btn-primary" if not actions else "btn-dark",
                })
        if is_exam_manager and not is_manager:
            ex_url = _safe_url("exams:session_create")
            if ex_url:
                actions.append({"label": "+ New Exam Session", "url": ex_url, "style": "btn-primary"})
        if is_manager:
            handover_url = _safe_url("exams:fee_settlement")
            if handover_url:
                actions.append({"label": "Trainer ₹250 Handover", "url": handover_url, "style": "btn-outline"})
        if is_manager or is_counsellor or is_trainer:
            rep_url = _safe_url("reports:hub")
            if rep_url:
                actions.append({"label": "Open Reports Hub", "url": rep_url, "style": "btn-dark"})
        return actions[:3]

    def _build_attendance_today(self, user, today, is_manager, is_batch_manager):
        is_full_view = is_manager or is_batch_manager

        active_qs = StudentCourse.objects.filter(
            status="ACTIVE",
            student__status="ACTIVE",
        ).filter(Q(start_date__isnull=True) | Q(start_date__lte=today)).select_related("trainer")

        att_qs = Attendance.objects.filter(date=today).select_related("student_course")

        if not is_full_view:
            active_qs = active_qs.filter(trainer=user)
            att_qs = att_qs.filter(student_course__trainer=user)

        att_by_sc = {a.student_course_id: a for a in att_qs}
        active_list = list(active_qs)

        active_student_ids = {sc.student_id for sc in active_list}
        present_ids, late_ids, absent_ids, leave_ids, holiday_ids = set(), set(), set(), set(), set()

        for att in att_by_sc.values():
            st_id = att.student_course.student_id
            if att.status == Attendance.Status.PRESENT:
                present_ids.add(st_id)
            elif att.status == Attendance.Status.LATE:
                late_ids.add(st_id)
            elif att.status == Attendance.Status.ABSENT:
                absent_ids.add(st_id)
            elif att.status == Attendance.Status.LEAVE:
                leave_ids.add(st_id)
            elif att.status == Attendance.Status.HOLIDAY:
                holiday_ids.add(st_id)

        came_today_ids = present_ids | late_ids
        absent_only = absent_ids - came_today_ids
        leave_only = leave_ids - came_today_ids - absent_only
        holiday_only = holiday_ids - came_today_ids - absent_only - leave_only

        unmarked_slots = [sc for sc in active_list if sc.pk not in att_by_sc]
        unmarked_student_ids = {sc.student_id for sc in unmarked_slots}

        trainer_unmarked_map = {}
        for sc in unmarked_slots:
            key = str(sc.trainer_id) if sc.trainer_id else "unassigned"
            name = (sc.trainer.get_full_name() or sc.trainer.username) if sc.trainer else "Unassigned"
            entry = trainer_unmarked_map.setdefault(key, {"key": key, "name": name, "count": 0})
            entry["count"] += 1

        unmarked_trainers = sorted(trainer_unmarked_map.values(), key=lambda x: x["count"], reverse=True)
        trainer_ids = [int(t["key"]) for t in unmarked_trainers if t["key"].isdigit()]

        nudged_ids = set()
        if trainer_ids:
            nudged_ids = set(
                WhatsAppLog.objects.filter(
                    event_code="UNMARKED_ATTENDANCE_NUDGE",
                    target_user_id__in=trainer_ids,
                    status__in=[WhatsAppLog.Status.OPENED_WAME, WhatsAppLog.Status.SENT],
                )
                .filter(
                    Q(reference_key__endswith=f":{today.isoformat()}")
                    | Q(reference_key="", sent_at__date=today)
                )
                .values_list("target_user_id", flat=True)
            )
        for t in unmarked_trainers:
            t["nudged_today"] = t["key"].isdigit() and int(t["key"]) in nudged_ids

        return {
            "is_full_view": is_full_view,
            "active_students": len(active_student_ids),
            "came_today": len(came_today_ids),
            "present": len(present_ids),
            "late": len(late_ids - present_ids),
            "absent": len(absent_only),
            "leave": len(leave_only),
            "holiday": len(holiday_only),
            "unmarked_students": len(unmarked_student_ids),
            "unmarked_slots": len(unmarked_slots),
            "unmarked_trainers": unmarked_trainers,
        }

    def _build_finance_today(self, user, today, is_manager):
        meta = get_installment_meta(Installment)
        inst_qs = Installment.objects.all()
        if meta["date_lookup"]:
            inst_qs = inst_qs.filter(**{meta["date_lookup"]: today})
        if not is_manager:
            inst_qs = inst_qs.filter(student__counsellor=user)

        main_today = inst_qs.aggregate(total=Sum(meta["amount_field"]))["total"] or Decimal("0.00")

        exam_today_qs = StudentExam.objects.filter(
            exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER,
            fee_collected_date=today,
        ).exclude(status=StudentExam.Status.CANCELLED)
        if not is_manager:
            exam_today_qs = exam_today_qs.filter(student_course__student__counsellor=user)
        exam_today = exam_today_qs.aggregate(total=Sum("exam_fee"))["total"] or Decimal("0.00")

        overdue_qs = InstallmentSchedule.objects.exclude(status__in=["PAID", "CANCELLED"]).filter(
            student__status="ACTIVE", due_date__lt=today
        )
        if not is_manager:
            overdue_qs = overdue_qs.filter(student__counsellor=user)

        overdue_agg = overdue_qs.aggregate(total=Sum("amount"), count=Count("id"))
        overdue_students = overdue_qs.values("student_id").distinct().count()

        return {
            "collected_today": main_today + exam_today,
            "main_today": main_today,
            "exam_today": exam_today,
            "overdue_count": overdue_agg["count"] or 0,
            "overdue_students": overdue_students,
            "overdue_amount": overdue_agg["total"] or Decimal("0.00"),
        }

    def _build_course_and_approval_alerts(
            self, user, is_manager, is_counsellor, is_trainer, is_course_manager, is_batch_manager
    ):
        today = timezone.localdate()
        sc_qs = StudentCourse.objects.all()
        if not (is_manager or is_course_manager or is_batch_manager):
            role_q = Q()
            if is_counsellor:
                role_q |= Q(student__counsellor=user)
            if is_trainer:
                role_q |= Q(trainer=user)
            sc_qs = sc_qs.filter(role_q).distinct()

        pending_start = sc_qs.filter(status=StudentCourse.Status.PENDING).count()
        on_hold = sc_qs.filter(status=StudentCourse.Status.ON_HOLD).count()
        overdue_courses = sc_qs.filter(
            status=StudentCourse.Status.ACTIVE,
            expected_end_date__lt=today,
            completion_date__isnull=True,
        ).count()

        ext_requests = 0
        if is_manager or is_course_manager:
            ext_requests = (
                    _safe_pending_model_count("students", "CourseExtensionRequest")
                    or _safe_pending_model_count("students", "DurationExtensionRequest")
            )

        fee_change_requests = 0
        batch_transfer_requests = 0
        if is_manager:
            fee_change_requests = (
                    _safe_pending_model_count("accounts", "FeeChangeRequest")
                    or _safe_pending_model_count("students", "FeeChangeRequest")
                    or _safe_pending_model_count("students", "StudentFeeChangeRequest")
            )
            batch_transfer_requests = _safe_pending_model_count("students", "BatchTransferRequest")

        return {
            "pending_start": pending_start,
            "on_hold": on_hold,
            "overdue_courses": overdue_courses,
            "ext_requests": ext_requests,
            "fee_change_requests": fee_change_requests,
            "batch_transfer_requests": batch_transfer_requests,
        }

    def _build_exam_and_cert_desk(self, user, today, is_manager, is_exam_manager, is_trainer):
        is_full_exam = is_manager or is_exam_manager

        upcoming_qs = ExamSession.objects.filter(
            status=ExamSession.Status.SCHEDULED, exam_date__gte=today
        ).annotate(
            reg_count=Count("student_exams", filter=~Q(student_exams__status=StudentExam.Status.CANCELLED))
        ).order_by("exam_date", "start_time")

        if not is_full_exam and is_trainer:
            upcoming_qs = upcoming_qs.filter(assigned_trainer=user)

        next_session = upcoming_qs.first()
        upcoming_count = upcoming_qs.count()

        pending_exams_qs = StudentExam.objects.filter(status=StudentExam.Status.REGISTERED)
        if not is_full_exam and is_trainer:
            pending_exams_qs = pending_exams_qs.filter(
                Q(student_course__trainer=user) | Q(session__assigned_trainer=user)
            ).distinct()
        pending_exams = pending_exams_qs.count()

        taken_qs = StudentExam.objects.filter(
            exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER,
            fee_collected_by__isnull=False,
        ).exclude(status=StudentExam.Status.CANCELLED)
        handover_qs = TrainerFeeHandover.objects.all()

        if not is_full_exam and is_trainer:
            taken_qs = taken_qs.filter(fee_collected_by=user)
            handover_qs = handover_qs.filter(trainer=user)

        taken_total = taken_qs.aggregate(total=Sum("exam_fee"))["total"] or Decimal("0.00")
        given_total = handover_qs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        pending_with_trainers = max(taken_total - given_total, Decimal("0.00"))

        trainers_holding_cash = 0
        if is_manager:
            taken_by_t = {
                row["fee_collected_by"]: row["total"]
                for row in taken_qs.values("fee_collected_by").annotate(total=Sum("exam_fee"))
            }
            given_by_t = {
                row["trainer"]: row["total"]
                for row in handover_qs.values("trainer").annotate(total=Sum("amount"))
            }
            per_trainer_pending = [
                amt - given_by_t.get(tid, Decimal("0.00"))
                for tid, amt in taken_by_t.items()
                if (amt - given_by_t.get(tid, Decimal("0.00"))) > 0
            ]
            trainers_holding_cash = len(per_trainer_pending)
            pending_with_trainers = sum(per_trainer_pending, Decimal("0.00"))

        certs_qs = Certificate.objects.all()
        if not is_full_exam and is_trainer:
            certs_qs = certs_qs.filter(
                Q(student_exam__student_course__trainer=user)
                | Q(student_exam__session__assigned_trainer=user)
            ).distinct()

        return {
            "next_session": next_session,
            "upcoming_count": upcoming_count,
            "pending_exams": pending_exams,
            "taken_total": taken_total,
            "given_total": given_total,
            "pending_with_trainers": pending_with_trainers,
            "trainers_holding_cash": trainers_holding_cash,
            "certs_not_created": certs_qs.filter(status=Certificate.Status.NOT_CREATED).count(),
            "certs_printed": certs_qs.filter(status=Certificate.Status.PRINTED).count(),
            "certs_remaining": certs_qs.exclude(status=Certificate.Status.GIVEN).count(),
        }

    def _build_pulse_kpis(
        self,
        user,
        is_sunday,
        is_manager,
        is_counsellor,
        is_trainer,
        is_exam_manager,
        is_batch_manager,
        is_course_manager,
        att_summary,
        finance_today,
        course_alerts,
        exam_cert_desk,
    ):
        if is_manager:
            ext_cnt = course_alerts["ext_requests"] if course_alerts else 0
            fee_cnt = course_alerts["fee_change_requests"] if course_alerts else 0
            transfer_cnt = course_alerts["batch_transfer_requests"] if course_alerts else 0
            cash_cnt = exam_cert_desk["trainers_holding_cash"] if exam_cert_desk else 0
            pending_mgr_actions = ext_cnt + fee_cnt + transfer_cnt + cash_cnt

            if transfer_cnt > 0:
                pending_url = _safe_url("students:batch_transfer_list", query="status=PENDING")
            elif fee_cnt > 0:
                pending_url = _safe_url("students:fee_change_list", "students:fee_change_requests",
                                        "students:fee_request_list")
            elif ext_cnt > 0:
                pending_url = _safe_url("students:extension_list")
            elif cash_cnt > 0:
                pending_url = _safe_url("exams:fee_settlement")
            else:
                pending_url = (
                        _safe_url("manager_actions", "dashboard:manager_actions")
                        or _safe_url("students:batch_transfer_list")
                        or _safe_url("students:extension_list")
                        or _safe_url("exams:fee_settlement")
                )

        if is_counsellor and finance_today:
            my_active = Student.objects.filter(counsellor=user, status="ACTIVE").count()
            return [
                {
                    "label": "My Collections Today",
                    "value": f"₹{finance_today['collected_today']:,.0f}",
                    "sub": f"Main ₹{finance_today['main_today']:,.0f} • Exam ₹{finance_today['exam_today']:,.0f}",
                    "accent": "#059669",
                    "url": _safe_url("reports:finance", query="preset=today"),
                },
                {
                    "label": "My Active Students",
                    "value": str(my_active),
                    "sub": "View student master report",
                    "accent": "#2563eb",
                    "url": _safe_url("reports:students"),
                },
                {
                    "label": "My Overdue Fees",
                    "value": f"₹{finance_today['overdue_amount']:,.0f}",
                    "sub": f"{finance_today['overdue_count']} overdue installment(s)",
                    "accent": "#dc2626" if finance_today["overdue_count"] > 0 else "#059669",
                    "url": _safe_url("reports:overdue"),
                },
                {
                    "label": "Overdue Courses",
                    "value": str(course_alerts["overdue_courses"]),
                    "sub": f"Pending Start: {course_alerts['pending_start']} • On Hold: {course_alerts['on_hold']}",
                    "accent": "#d97706",
                    "url": _safe_url("students:course_tracker"),
                },
                {
                    "label": "Pending Manager Actions",
                    "value": str(pending_mgr_actions),
                    "sub": f"Transfers: {transfer_cnt} • Fee: {fee_cnt} • Ext: {ext_cnt} • Cash: {cash_cnt}",
                    "accent": "#d97706" if pending_mgr_actions > 0 else "#059669",
                    "url": pending_url,
                }
            ]

        if is_trainer and att_summary and exam_cert_desk:
            return [
                {
                    "label": "My Students Today",
                    "value": f"{att_summary['came_today']} / {att_summary['active_students']}",
                    "sub": f"Absent: {att_summary['absent']} • Leave/Hol: {att_summary['leave'] + att_summary['holiday']}",
                    "accent": "#2563eb",
                    "url": _safe_url("reports:attendance_monitor"),
                },
                {
                    "label": "My Unmarked Today",
                    "value": str(att_summary["unmarked_students"]),
                    "sub": "Sunday — Weekly Off" if is_sunday else "Pending roll-call entries",
                    "accent": "#dc2626" if (att_summary["unmarked_students"] > 0 and not is_sunday) else "#059669",
                    "url": _safe_url("reports:attendance_monitor", query="only_unmarked=1"),
                },
                {
                    "label": "Pending ₹250 Handover",
                    "value": f"₹{exam_cert_desk['pending_with_trainers']:,.0f}",
                    "sub": f"Taken ₹{exam_cert_desk['taken_total']:,.0f} • Given ₹{exam_cert_desk['given_total']:,.0f}",
                    "accent": "#d97706" if exam_cert_desk["pending_with_trainers"] > 0 else "#059669",
                    "url": _safe_url("exams:fee_settlement"),
                },
                {
                    "label": "Assigned Exam Sessions",
                    "value": str(exam_cert_desk["upcoming_count"]),
                    "sub": f"{exam_cert_desk['pending_exams']} registered student(s) pending",
                    "accent": "#111111",
                    "url": _safe_url("exams:session_list"),
                },
            ]

        if is_exam_manager and exam_cert_desk:
            return [
                {
                    "label": "Upcoming Exam Sessions",
                    "value": str(exam_cert_desk["upcoming_count"]),
                    "sub": "Scheduled exam slots",
                    "accent": "#2563eb",
                    "url": _safe_url("exams:session_list"),
                },
                {
                    "label": "Pending Exams",
                    "value": str(exam_cert_desk["pending_exams"]),
                    "sub": "Registered, marks pending",
                    "accent": "#d97706",
                    "url": _safe_url("exams:session_list"),
                },
                {
                    "label": "Certs In Classroom",
                    "value": str(exam_cert_desk["certs_printed"]),
                    "sub": "Printed, waiting for student pickup",
                    "accent": "#059669",
                    "url": _safe_url("certificates:certificate_list", query="status=PRINTED"),
                },
                {
                    "label": "Certs Pending Design",
                    "value": str(exam_cert_desk["certs_not_created"]),
                    "sub": f"{exam_cert_desk['certs_remaining']} total not yet given",
                    "accent": "#dc2626",
                    "url": _safe_url("certificates:certificate_list", query="status=NOT_CREATED"),
                },
            ]

        if is_batch_manager and att_summary and course_alerts:
            return [
                {
                    "label": "Today's Attendance",
                    "value": f"{att_summary['came_today']} / {att_summary['active_students']}",
                    "sub": f"Absent: {att_summary['absent']} • Holiday/Leave: {att_summary['holiday'] + att_summary['leave']}",
                    "accent": "#2563eb",
                    "url": _safe_url("attendance:take_attendance", "attendance:roll_call"),
                },
                {
                    "label": "Unmarked Today",
                    "value": str(att_summary["unmarked_students"]),
                    "sub": "Sunday — Weekly Off" if is_sunday else f"{att_summary['unmarked_slots']} slot(s) pending",
                    "accent": "#dc2626" if (att_summary["unmarked_students"] > 0 and not is_sunday) else "#059669",
                    "url": _safe_url("attendance:take_attendance", "attendance:roll_call"),
                },
                {
                    "label": "Pending Start Courses",
                    "value": str(course_alerts["pending_start"]),
                    "sub": "Waiting for batch/start date",
                    "accent": "#d97706",
                    "url": _safe_url("students:course_tracker", query="status=PENDING"),
                },
                {
                    "label": "Overdue Courses",
                    "value": str(course_alerts["overdue_courses"]),
                    "sub": f"On Hold (Holiday): {course_alerts['on_hold']}",
                    "accent": "#dc2626" if course_alerts["overdue_courses"] > 0 else "#059669",
                    "url": _safe_url("students:course_tracker", query="status=OVERDUE"),
                },
            ]

        if is_course_manager and course_alerts:
            return [
                {
                    "label": "Extension Approvals",
                    "value": str(course_alerts["ext_requests"]),
                    "sub": "Pending review",
                    "accent": "#d97706" if course_alerts["ext_requests"] > 0 else "#059669",
                    "url": _safe_url("students:extension_list"),
                },
                {
                    "label": "Overdue Courses",
                    "value": str(course_alerts["overdue_courses"]),
                    "sub": "Past expected completion date",
                    "accent": "#dc2626" if course_alerts["overdue_courses"] > 0 else "#059669",
                    "url": _safe_url("students:course_tracker", query="status=OVERDUE"),
                },
                {
                    "label": "Pending Start",
                    "value": str(course_alerts["pending_start"]),
                    "sub": "Not yet started",
                    "accent": "#2563eb",
                    "url": _safe_url("students:course_tracker", query="status=PENDING"),
                },
                {
                    "label": "On Hold (Holiday)",
                    "value": str(course_alerts["on_hold"]),
                    "sub": "Temporarily paused",
                    "accent": "#7c3aed",
                    "url": _safe_url("students:course_tracker", query="status=ON_HOLD"),
                },
            ]

        return []

    def _build_workspace_cards(
        self,
        user,
        is_manager,
        is_counsellor,
        is_trainer,
        is_exam_manager,
        is_batch_manager,
        is_course_manager,
        is_telecaller,
        course_alerts,
        exam_cert_desk,
    ):
        cards = []

        if is_manager or is_counsellor or is_batch_manager or is_trainer:
            st_qs = Student.objects.filter(status="ACTIVE")
            if not (is_manager or is_batch_manager):
                role_q = Q()
                if is_counsellor:
                    role_q |= Q(counsellor=user)
                if is_trainer:
                    role_q |= Q(enrollments__trainer=user)
                if role_q:
                    st_qs = st_qs.filter(role_q).distinct()
            cards.append({
                "title": "Students & Admissions",
                "desc": "Profiles, fee installments, payment schedules, and activity logs.",
                "stat": f"{st_qs.count()} Active",
                "url": _safe_url("students:student_list"),
                "accent": "#111111",
            })

        if is_manager or is_batch_manager or is_trainer:
            cards.append({
                "title": "Daily Attendance & Duty",
                "desc": "Batch roll-call, planned student holidays, and staff duty shifts.",
                "stat": "Live Roll-Call",
                "url": _safe_url(
                    "attendance:take_attendance",
                    "attendance:roll_call",
                    "attendance:mark_attendance",
                    "reports:attendance_monitor",
                ),
                "accent": "#2563eb",
            })

        if is_manager or is_course_manager or is_batch_manager or is_trainer or is_counsellor:
            stat = (
                f"{course_alerts['pending_start']} Pending • {course_alerts['overdue_courses']} Overdue"
                if course_alerts
                else "Track Deadlines"
            )
            cards.append({
                "title": "Course Duration Tracker",
                "desc": "Working-day schedules, pending starts, holiday holds, and extensions.",
                "stat": stat,
                "url": _safe_url("students:course_tracker"),
                "accent": "#059669",
            })

        if is_manager or is_exam_manager or is_trainer:
            stat = f"{exam_cert_desk['pending_exams']} Pending Exams" if exam_cert_desk else "Manage Slots"
            cards.append({
                "title": "Exam Sessions & Marks",
                "desc": "Saturday exam slots, practical topics, 100-mark sheets, and ₹250 ledger.",
                "stat": stat,
                "url": _safe_url("exams:session_list"),
                "accent": "#d32017",
            })

        if is_manager or is_exam_manager or is_batch_manager or is_counsellor or is_trainer:
            remaining = (
                exam_cert_desk["certs_remaining"]
                if exam_cert_desk
                else Certificate.objects.exclude(status=Certificate.Status.GIVEN).count()
            )
            cards.append({
                "title": "Certificates Pipeline",
                "desc": "Session-wise bulk updates: Pending → Created → Printed → Given.",
                "stat": f"{remaining} Remaining",
                "url": _safe_url("certificates:certificate_list"),
                "accent": "#7c3aed",
            })

        if is_manager or is_counsellor or is_trainer:
            cards.append({
                "title": "Reports & Analytics Hub",
                "desc": "Interactive charts, finance ledgers, trainer & batch utilization, CSV exports.",
                "stat": "7 Live Reports",
                "url": _safe_url("reports:hub"),
                "accent": "#0891b2",
            })

        if is_manager or is_counsellor or is_telecaller:
            enq_url = _safe_url("enquiries:enquiry_list", "enquiries:list", "leads:list", "telecaller:dashboard")
            if enq_url:
                cards.append({
                    "title": "Enquiries & Telecaller Desk",
                    "desc": "Manage incoming leads, daily follow-ups, and walk-in conversions.",
                    "stat": "Active Desk",
                    "url": enq_url,
                    "accent": "#d97706",
                })

        if is_manager or is_course_manager:
            center_url = _safe_url("centers:center_list", "centers:list", "centers:occupancy_grid")
            course_url = _safe_url("courses:course_list", "courses:list")
            if center_url:
                cards.append({
                    "title": "Centers & Batch Slots",
                    "desc": "Manage branches, PC seat capacity, and 1-hour batch timetables.",
                    "stat": f"{Center.objects.filter(is_active=True).count()} Centers",
                    "url": center_url,
                    "accent": "#374151",
                })
            if course_url:
                cards.append({
                    "title": "Courses & Fee Catalog",
                    "desc": "Configure Computer & English courses, durations, and base fees.",
                    "stat": f"{Course.objects.filter(is_active=True).count()} Courses",
                    "url": course_url,
                    "accent": "#374151",
                })
            if is_manager:
                emp_url = _safe_url("employees:employee_list")
                if emp_url:
                    cards.append({
                        "title": "Employees & Staff HR",
                        "desc": "Add staff, assign roles, view performance profiles, and manage access.",
                        "stat": f"{Employee.objects.filter(user__is_active=True).count()} Active Staff",
                        "url": emp_url,
                        "accent": "#111111",
                    })

        wa_url = _safe_url("whatsapp:hub")
        if wa_url:
            today_local = timezone.localdate()
            wa_qs = WhatsAppLog.objects.filter(sent_at__date=today_local)
            if not is_manager:
                wa_qs = wa_qs.filter(sent_by=user)
            cards.append({
                "title": "WhatsApp Center",
                "desc": "Send fee reminders, attendance alerts, manage templates, and view audit logs.",
                "stat": f"{wa_qs.count()} Sent Today",
                "url": wa_url,
                "accent": "#16a34a",
            })

        return [c for c in cards if c["url"]]

class ManagerActionsView(RoleRequiredMixin, TemplateView):
    """
    Unified Manager Actions Hub:
    Displays all pending Batch Transfers, Fee Change Requests, Course Extensions,
    and Trainer ₹250 Exam Cash Handovers on one page with inline actions.
    """
    template_name = "dashboard/manager_actions.html"
    allowed_roles = [RoleChoices.MANAGER]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()

        # 1. Pending Center & Batch Transfers
        pending_transfers = list(
            BatchTransferRequest.objects.filter(status=BatchTransferRequest.Status.PENDING)
            .select_related(
                "student_course__student",
                "student_course__course",
                "from_center",
                "from_batch",
                "from_trainer",
                "to_center",
                "to_batch",
                "to_trainer",
                "requested_by",
            )
            .order_by("created_at")
        )

        # 2. Pending Fee Change Requests (batch-load linked Student objects cleanly)
        pending_fee_requests = list(
            FeeChangeRequest.objects.filter(status=FeeChangeRequest.Status.PENDING)
            .select_related("requested_by")
            .order_by("created_at")
        )
        fee_student_ids = [
            r.target_record_id
            for r in pending_fee_requests
            if r.target_type == FeeChangeRequest.TargetType.COURSE_FEE and r.target_record_id
        ]
        students_by_id = Student.objects.in_bulk(fee_student_ids) if fee_student_ids else {}
        for req in pending_fee_requests:
            req.student_obj = students_by_id.get(req.target_record_id)

        # 3. Pending Course Extension Requests
        pending_extensions = list(
            CourseExtensionRequest.objects.filter(status=CourseExtensionRequest.Status.PENDING)
            .select_related(
                "student_course__student",
                "student_course__course",
                "student_course__batch",
                "requested_by",
            )
            .order_by("created_at")
        )

        # 4. Trainers Holding Unsettled ₹250 Exam Cash
        taken_rows = (
            StudentExam.objects.filter(
                exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER,
                fee_collected_by__isnull=False,
            )
            .exclude(status=StudentExam.Status.CANCELLED)
            .values("fee_collected_by")
            .annotate(total=Sum("exam_fee"), student_count=Count("id"))
        )
        given_map = {
            row["trainer"]: row["total"] or Decimal("0.00")
            for row in TrainerFeeHandover.objects.values("trainer").annotate(total=Sum("amount"))
        }

        pending_trainer_ids = [
            row["fee_collected_by"]
            for row in taken_rows
            if ((row["total"] or Decimal("0.00")) - given_map.get(row["fee_collected_by"], Decimal("0.00"))) > 0
        ]
        trainers_by_id = (
            User.objects.filter(pk__in=pending_trainer_ids)
            .select_related("employee_profile")
            .in_bulk()
            if pending_trainer_ids
            else {}
        )

        pending_cash_rows = []
        total_cash_pending = Decimal("0.00")
        for row in taken_rows:
            tid = row["fee_collected_by"]
            taken = row["total"] or Decimal("0.00")
            given = given_map.get(tid, Decimal("0.00"))
            pending = taken - given
            if pending > 0 and tid in trainers_by_id:
                t_user = trainers_by_id[tid]
                total_cash_pending += pending
                pending_cash_rows.append({
                    "trainer": t_user,
                    "trainer_name": t_user.get_full_name().strip() or t_user.username,
                    "student_count": row["student_count"],
                    "taken": taken,
                    "given": given,
                    "pending": pending,
                })
        pending_cash_rows.sort(key=lambda r: r["pending"], reverse=True)

        counts = {
            "transfers": len(pending_transfers),
            "fee_changes": len(pending_fee_requests),
            "extensions": len(pending_extensions),
            "cash_trainers": len(pending_cash_rows),
            "total": (
                len(pending_transfers)
                + len(pending_fee_requests)
                + len(pending_extensions)
                + len(pending_cash_rows)
            ),
        }

        context.update({
            "today": today,
            "counts": counts,
            "pending_transfers": pending_transfers,
            "pending_fee_requests": pending_fee_requests,
            "pending_extensions": pending_extensions,
            "pending_cash_rows": pending_cash_rows,
            "total_cash_pending": total_cash_pending,
            "payment_modes": StudentExam.PaymentMode.choices,
        })
        return context