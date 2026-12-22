from datetime import timedelta
from calendar import month_name
from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone
from django.views import View
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect

from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices, User
from attendance.models import Attendance
from centers.models import Center
from students.models import StudentCourse,Student

from ..utils import build_csv_response, parse_date
from whatsapp.services import (
    auto_attendance_alert_for_not_marked_students,
    get_provider,
    get_unmarked_nudge_map,
    get_user_display_name,
    get_user_phone,
    normalize_phone,
    send_unmarked_attendance_alert_to_trainer,
    auto_send_monthly_parent_attendance,
    get_monthly_parent_attendance_rows,
    send_monthly_attendance_to_parent,
)


class DailyAttendanceMonitorView(RoleRequiredMixin, View):
    """
    Daily Attendance Monitor & Unmarked Attendance Tracker.
    - Manager: Full institute KPIs, trainer compliance table, 1-click WhatsApp alerts,
      center/batch filters, interactive charts, and CSV export.
    - Trainer: Strictly own students' KPIs, own unmarked alerts pinned at top, and CSV export.
    """
    template_name = "reports/attendance_monitor.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.TRAINER]

    def get(self, request):
        user = request.user
        is_manager = user.is_manager
        is_full_view = is_manager or user.is_batch_manager
        today = timezone.localdate()

        selected_date = parse_date(request.GET.get("date"), today)
        is_sunday = selected_date.weekday() == 6

        center_id = request.GET.get("center") or ""
        batch_id = request.GET.get("batch") or ""
        only_unmarked = request.GET.get("only_unmarked") == "1"
        student_status_filter = request.GET.get("st_filter") or ""

        # Strict role scoping: Trainers can ONLY view their own records
        selected_trainer_key = (
            (request.GET.get("trainer") or "") if is_full_view else str(user.pk)
        )

        # 1. Total Enrolled (non-dropped) & Active Expected Enrollments
        all_enrolled_qs = StudentCourse.objects.exclude(status="DROPPED").select_related(
            "student", "course", "trainer", "center", "batch"
        )
        active_expected_qs = StudentCourse.objects.filter(
            status="ACTIVE",
            student__status="ACTIVE",
        ).filter(
            Q(start_date__isnull=True) | Q(start_date__lte=selected_date)
        ).select_related("student", "course", "trainer", "trainer__employee_profile", "center", "batch")

        att_qs = Attendance.objects.filter(date=selected_date).select_related(
            "student_course__student",
            "student_course__course",
            "student_course__trainer",
            "student_course__center",
            "student_course__batch",
            "marked_by",
        )

        # Scope to logged-in trainer if not Manager
        if not is_manager:
            all_enrolled_qs = all_enrolled_qs.filter(trainer=user)
            active_expected_qs = active_expected_qs.filter(trainer=user)
            att_qs = att_qs.filter(student_course__trainer=user)

        if not is_full_view:
            all_enrolled_qs = all_enrolled_qs.filter(trainer=user)
            active_expected_qs = active_expected_qs.filter(trainer=user)
            att_qs = att_qs.filter(student_course__trainer=user)

        # Optional Center & Batch filters
        if center_id:
            all_enrolled_qs = all_enrolled_qs.filter(center_id=center_id)
            active_expected_qs = active_expected_qs.filter(center_id=center_id)
            att_qs = att_qs.filter(student_course__center_id=center_id)
        if batch_id:
            all_enrolled_qs = all_enrolled_qs.filter(batch_id=batch_id)
            active_expected_qs = active_expected_qs.filter(batch_id=batch_id)
            att_qs = att_qs.filter(student_course__batch_id=batch_id)

        # Map attendance records by student_course_id
        att_by_sc = {att.student_course_id: att for att in att_qs}
        active_list = list(active_expected_qs.order_by("student__name", "course__code"))

        # 2. Unique Student KPIs (avoids double-counting multi-course students)
        total_enrolled_students = all_enrolled_qs.values("student_id").distinct().count()
        active_student_ids = {sc.student_id for sc in active_list}

        present_only_ids = set()
        late_ids = set()
        absent_ids = set()
        leave_ids = set()
        holiday_ids = set()

        for att in att_by_sc.values():
            st_id = att.student_course.student_id
            if att.status == Attendance.Status.PRESENT:
                present_only_ids.add(st_id)
            elif att.status == Attendance.Status.LATE:
                late_ids.add(st_id)
            elif att.status == Attendance.Status.ABSENT:
                absent_ids.add(st_id)
            elif att.status == Attendance.Status.LEAVE:
                leave_ids.add(st_id)
            elif att.status == Attendance.Status.HOLIDAY:
                holiday_ids.add(st_id)

        came_today_ids = present_only_ids | late_ids
        absent_only_ids = absent_ids - came_today_ids
        leave_only_ids = leave_ids - came_today_ids - absent_only_ids
        holiday_only_ids = holiday_ids - came_today_ids - absent_only_ids - leave_only_ids

        unmarked_enrollments = [sc for sc in active_list if sc.pk not in att_by_sc]
        unmarked_student_ids = {sc.student_id for sc in unmarked_enrollments}

        kpis = {
            "total_enrolled_students": total_enrolled_students,
            "active_students": len(active_student_ids),
            "active_enrollments": len(active_list),
            "came_today": len(came_today_ids),
            "present_only": len(present_only_ids),
            "late_count": len(late_ids - present_only_ids),
            "absent": len(absent_only_ids),
            "leave": len(leave_only_ids),
            "holiday": len(holiday_only_ids),
            "unmarked_students": len(unmarked_student_ids),
            "unmarked_enrollments": len(unmarked_enrollments),
        }

        # 3. Trainer-Wise Compliance Breakdown (Enrollment-level accountability)
        trainer_map = {}

        def _get_trainer_bucket(trainer_obj):
            key = str(trainer_obj.pk) if trainer_obj else "unassigned"
            name = (trainer_obj.get_full_name() or trainer_obj.username) if trainer_obj else "Unassigned Trainer"
            return trainer_map.setdefault(
                key,
                {
                    "trainer_obj": trainer_obj,
                    "trainer_id": trainer_obj.pk if trainer_obj else None,
                    "trainer_key": key,
                    "trainer_name": name,
                    "active_count": 0,
                    "present": 0,
                    "late": 0,
                    "absent": 0,
                    "leave": 0,
                    "holiday": 0,
                    "unmarked": 0,
                    "marked": 0,
                    "records": [],
                    "has_phone": False,
                    "last_nudge": None,
                },
            )

        seen_sc_ids = set()
        for sc in active_list:
            seen_sc_ids.add(sc.pk)
            bucket = _get_trainer_bucket(sc.trainer)
            bucket["active_count"] += 1
            att = att_by_sc.get(sc.pk)

            if att is None:
                bucket["unmarked"] += 1
                status_code = "UNMARKED"
                status_label = "Not Marked"
            else:
                bucket["marked"] += 1
                status_code = att.status
                status_label = att.get_status_display()
                if att.status == Attendance.Status.PRESENT:
                    bucket["present"] += 1
                elif att.status == Attendance.Status.LATE:
                    bucket["late"] += 1
                elif att.status == Attendance.Status.ABSENT:
                    bucket["absent"] += 1
                elif att.status == Attendance.Status.LEAVE:
                    bucket["leave"] += 1
                elif att.status == Attendance.Status.HOLIDAY:
                    bucket["holiday"] += 1

            bucket["records"].append({
                "student_course": sc,
                "student": sc.student,
                "course": sc.course,
                "center_name": sc.center.name if sc.center else "—",
                "batch_name": sc.batch.name if sc.batch else "—",
                "batch_timing": (
                    f"{sc.batch.start_time.strftime('%I:%M %p')}–{sc.batch.end_time.strftime('%I:%M %p')}"
                    if sc.batch and getattr(sc.batch, "start_time", None) and getattr(sc.batch, "end_time", None)
                    else ""
                ),
                "attendance": att,
                "status_code": status_code,
                "status_label": status_label,
                "remarks": att.remarks if att else "",
                "marked_by": (
                    (att.marked_by.get_full_name() or att.marked_by.username)
                    if att and att.marked_by
                    else "—"
                ),
            })

        # Also attach ON_HOLD / planned HOLIDAY attendance records to their trainer's drilldown
        for sc_id, att in att_by_sc.items():
            if sc_id in seen_sc_ids:
                continue
            sc = att.student_course
            bucket = _get_trainer_bucket(sc.trainer)
            if att.status == Attendance.Status.HOLIDAY:
                bucket["holiday"] += 1
            elif att.status == Attendance.Status.LEAVE:
                bucket["leave"] += 1
            elif att.status == Attendance.Status.PRESENT:
                bucket["present"] += 1
            elif att.status == Attendance.Status.LATE:
                bucket["late"] += 1
            elif att.status == Attendance.Status.ABSENT:
                bucket["absent"] += 1

            bucket["records"].append({
                "student_course": sc,
                "student": sc.student,
                "course": sc.course,
                "center_name": sc.center.name if sc.center else "—",
                "batch_name": sc.batch.name if sc.batch else "—",
                "batch_timing": "",
                "attendance": att,
                "status_code": att.status,
                "status_label": f"{att.get_status_display()} ({sc.get_status_display()})",
                "remarks": att.remarks,
                "marked_by": (
                    (att.marked_by.get_full_name() or att.marked_by.username)
                    if att and att.marked_by
                    else "—"
                ),
            })

        # Attach WhatsApp alert availability & last sent timestamp (Manager only)
        wa_provider = get_provider()
        if is_manager and not is_sunday:
            nudge_map = get_unmarked_nudge_map(selected_date)
            for bucket in trainer_map.values():
                t_obj = bucket["trainer_obj"]
                if not t_obj:
                    continue
                bucket["has_phone"] = bool(normalize_phone(get_user_phone(t_obj)))
                bucket["last_nudge"] = nudge_map.get(t_obj.pk)

        trainer_rows = list(trainer_map.values())
        if only_unmarked:
            trainer_rows = [r for r in trainer_rows if r["unmarked"] > 0]
        trainer_rows.sort(key=lambda r: (r["unmarked"], r["active_count"]), reverse=True)

        trainers_with_unmarked_count = sum(1 for r in trainer_map.values() if r["unmarked"] > 0)

        # 4. Selected Trainer Drill-Down Student List (Unmarked pinned first)
        status_sort_order = {
            "UNMARKED": 0,
            Attendance.Status.ABSENT: 1,
            Attendance.Status.LEAVE: 2,
            Attendance.Status.HOLIDAY: 3,
            Attendance.Status.LATE: 4,
            Attendance.Status.PRESENT: 5,
        }
        selected_trainer_data = trainer_map.get(selected_trainer_key) if selected_trainer_key else None
        drilldown_records = []
        if selected_trainer_data:
            drilldown_records = sorted(
                selected_trainer_data["records"],
                key=lambda r: (status_sort_order.get(r["status_code"], 9), r["student"].name.lower()),
            )
            if student_status_filter == "UNMARKED":
                drilldown_records = [r for r in drilldown_records if r["status_code"] == "UNMARKED"]
            elif student_status_filter == "CAME":
                drilldown_records = [
                    r for r in drilldown_records if r["status_code"] in (Attendance.Status.PRESENT, Attendance.Status.LATE)
                ]
            elif student_status_filter:
                drilldown_records = [r for r in drilldown_records if r["status_code"] == student_status_filter]

        # 5. Filter-Aware CSV Export
        export_mode = request.GET.get("export") or ""
        if export_mode == "csv":
            if selected_trainer_data:
                export_rows = [
                    [
                        selected_date.strftime("%Y-%m-%d"),
                        selected_trainer_data["trainer_name"],
                        r["student"].short_id,
                        r["student"].name,
                        r["student"].mobile_no,
                        f"{r['course'].code} - {r['course'].name}",
                        r["center_name"],
                        r["batch_name"],
                        r["status_label"],
                        r["marked_by"],
                        r["remarks"],
                    ]
                    for r in drilldown_records
                ]
                fname = f"matrix_attendance_{selected_trainer_data['trainer_name'].replace(' ', '_')}_{selected_date}.csv"
            else:
                export_rows = []
                for tr in trainer_rows:
                    for r in tr["records"]:
                        if only_unmarked and r["status_code"] != "UNMARKED":
                            continue
                        export_rows.append([
                            selected_date.strftime("%Y-%m-%d"),
                            tr["trainer_name"],
                            r["student"].short_id,
                            r["student"].name,
                            r["student"].mobile_no,
                            f"{r['course'].code} - {r['course'].name}",
                            r["center_name"],
                            r["batch_name"],
                            r["status_label"],
                            r["marked_by"],
                            r["remarks"],
                        ])
                fname = f"matrix_daily_attendance_monitor_{selected_date}.csv"

            return build_csv_response(
                filename=fname,
                headers=[
                    "Date", "Trainer", "Student ID", "Student Name", "Mobile",
                    "Course", "Center", "Batch", "Attendance Status", "Marked By", "Remarks",
                ],
                rows=export_rows,
            )

        # Batch dropdown queryset
        BatchModel = StudentCourse._meta.get_field("batch").related_model
        batches_qs = BatchModel.objects.all()
        if hasattr(BatchModel, "is_active"):
            batches_qs = batches_qs.filter(is_active=True)

        charts_data = {
            "is_manager": is_manager,
            "daily_split": {
                "labels": ["Present", "Late", "Absent", "Leave", "Holiday", "Unmarked"],
                "values": [
                    kpis["present_only"],
                    kpis["late_count"],
                    kpis["absent"],
                    kpis["leave"],
                    kpis["holiday"],
                    kpis["unmarked_students"],
                ],
            },
            "trainers": {
                "labels": [r["trainer_name"] for r in trainer_rows],
                "marked": [r["marked"] for r in trainer_rows],
                "unmarked": [r["unmarked"] for r in trainer_rows],
            },
        }

        return render(
            request,
            self.template_name,
            {
                "is_manager": is_manager,
                "wa_provider": wa_provider,
                "today": today,
                "yesterday": today - timedelta(days=1),
                "selected_date": selected_date,
                "is_sunday": is_sunday,
                "centers": Center.objects.filter(is_active=True).order_by("name"),
                "batches": batches_qs.order_by("name"),
                "selected_center": center_id,
                "selected_batch": batch_id,
                "only_unmarked": only_unmarked,
                "selected_trainer_key": selected_trainer_key,
                "student_status_filter": student_status_filter,
                "kpis": kpis,
                "trainers_with_unmarked_count": trainers_with_unmarked_count,
                "trainer_rows": trainer_rows,
                "selected_trainer_data": selected_trainer_data,
                "drilldown_records": drilldown_records,
                "charts_data": charts_data,
            },
        )

    def post(self, request):
        """Manager triggers single-trainer WhatsApp alert or bulk auto-alert for unmarked students."""
        if not request.user.is_manager:
            raise PermissionDenied("Only Managers can send unmarked attendance alerts.")

        action = request.POST.get("action") or "remind_one"
        selected_date = parse_date(request.POST.get("date"), timezone.localdate())
        is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

        if action == "remind_all":
            summary = auto_attendance_alert_for_not_marked_students(
                target_date=selected_date,
                sent_by=request.user,
                skip_already_sent=True,
                force=True,
            )
            if summary["sent"] > 0:
                messages.success(
                    request,
                    f"Auto-alert sent to {summary['sent']} trainer(s) "
                    f"(skipped {summary['skipped_already_sent']} already alerted, "
                    f"{summary['skipped_no_phone']} without phone).",
                )
            elif summary["failed"] > 0:
                messages.error(request, f"Failed to send {summary['failed']} alert(s). Check WhatsApp Logs.")
            else:
                messages.info(request, "No new trainers needed an alert for this date.")
            return redirect(request.get_full_path())

        trainer_id = request.POST.get("trainer_id")
        unmarked_count = int(request.POST.get("unmarked_count") or 0)
        trainer = get_object_or_404(User.objects.select_related("employee_profile"), pk=trainer_id)

        result = send_unmarked_attendance_alert_to_trainer(
            trainer,
            target_date=selected_date,
            unmarked_count=unmarked_count,
            sent_by=request.user,
        )

        if is_ajax:
            return JsonResponse(result, status=200 if result.get("ok") else 400)

        if result.get("ok"):
            if result.get("provider") == "wa_me" and result.get("wa_url"):
                return redirect(result["wa_url"])
            messages.success(
                request,
                f"WhatsApp attendance alert sent to {get_user_display_name(trainer)}.",
            )
        else:
            messages.error(request, result.get("error") or "Could not send WhatsApp alert.")

        return redirect(request.get_full_path())

def _parse_year_month(raw_ym: str, fallback_date):
    """Parses 'YYYY-MM' from <input type='month'>; defaults cleanly on invalid input."""
    if raw_ym:
        try:
            y_str, m_str = raw_ym.strip().split("-")
            y, m = int(y_str), int(m_str)
            if 2000 <= y <= 2100 and 1 <= m <= 12:
                return y, m
        except (ValueError, TypeError):
            pass
    return fallback_date.year, fallback_date.month


class MonthlyParentAttendanceReportView(RoleRequiredMixin, View):
    """
    Monthly Parent Attendance Report & WhatsApp Sender.
    - Aggregates distinct-date attendance per active student for a selected month.
    - Sends monthly report directly to `student.guardian_mobile` via WhatsApp.
    - Supports CSV export and Meta Cloud API bulk auto-send for Managers.
    """
    template_name = "reports/monthly_parent_attendance.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR, RoleChoices.BATCH_MANAGER]

    def _default_report_date(self):
        today = timezone.localdate()
        # Between the 1st and 5th of a new month, default to the previous month
        if today.day <= 5:
            return today.replace(day=1) - timedelta(days=1)
        return today

    def get(self, request):
        today = timezone.localdate()
        prev_month_date = today.replace(day=1) - timedelta(days=1)

        year, month = _parse_year_month(request.GET.get("month"), self._default_report_date())
        selected_ym = f"{year}-{month:02d}"
        month_label = f"{month_name[month]} {year}"

        center_id = request.GET.get("center") or ""
        batch_id = request.GET.get("batch") or ""
        trainer_id = request.GET.get("trainer") or ""
        only_low = request.GET.get("only_low") == "1"
        only_unsent = request.GET.get("only_unsent") == "1"
        search_q = (request.GET.get("q") or "").strip()

        rows = get_monthly_parent_attendance_rows(
            year,
            month,
            center_id=center_id,
            batch_id=batch_id,
            trainer_id=trainer_id,
            only_low=only_low,
            only_unsent=only_unsent,
            search_q=search_q,
        )

        # Filter-aware CSV Export
        if request.GET.get("export") == "csv":
            csv_rows = [
                [
                    month_label,
                    r["student"].short_id,
                    r["student"].name,
                    r["courses_display"],
                    r["guardian_name"],
                    r["guardian_mobile"] or "Missing",
                    r["present_days"],
                    r["late_days"],
                    r["absent_days"],
                    r["leave_days"],
                    r["total_days"],
                    f"{r['attendance_pct']}%",
                    (
                        f"Sent {r['last_sent'].sent_at.strftime('%d %b %I:%M %p')}"
                        if r["last_sent"]
                        else "Pending"
                    ),
                ]
                for r in rows
            ]
            return build_csv_response(
                filename=f"matrix_monthly_parent_attendance_{selected_ym}.csv",
                headers=[
                    "Month", "Student ID", "Student Name", "Courses", "Guardian Name",
                    "Guardian Phone", "Present", "Late", "Absent", "Leave",
                    "Total Classes", "Attendance %", "WhatsApp Status",
                ],
                rows=csv_rows,
            )

        tracked_rows = [r for r in rows if r["total_days"] > 0]
        avg_pct = (
            round(sum(r["attendance_pct"] for r in tracked_rows) / len(tracked_rows))
            if tracked_rows
            else 0
        )
        sent_count = sum(1 for r in rows if r["last_sent"] is not None)
        ready_pending_count = sum(
            1 for r in rows if r["total_days"] > 0 and r["has_guardian_phone"] and r["last_sent"] is None
        )

        kpis = {
            "total_students": len(rows),
            "avg_pct": avg_pct,
            "low_attendance": sum(1 for r in rows if r["is_low"]),
            "missing_guardian_phone": sum(1 for r in rows if not r["has_guardian_phone"]),
            "sent_count": sent_count,
            "ready_pending_count": ready_pending_count,
        }

        BatchModel = StudentCourse._meta.get_field("batch").related_model
        batches_qs = BatchModel.objects.all()
        if hasattr(BatchModel, "is_active"):
            batches_qs = batches_qs.filter(is_active=True)

        trainers_qs = User.objects.filter(
            groups__name=RoleChoices.TRAINER, is_active=True
        ).distinct().order_by("first_name", "username")

        return render(
            request,
            self.template_name,
            {
                "is_manager": request.user.is_manager,
                "wa_provider": get_provider(),
                "selected_ym": selected_ym,
                "month_label": month_label,
                "this_ym": f"{today.year}-{today.month:02d}",
                "last_ym": f"{prev_month_date.year}-{prev_month_date.month:02d}",
                "centers": Center.objects.filter(is_active=True).order_by("name"),
                "batches": batches_qs.order_by("name"),
                "trainers": trainers_qs,
                "selected_center": center_id,
                "selected_batch": batch_id,
                "selected_trainer": trainer_id,
                "only_low": only_low,
                "only_unsent": only_unsent,
                "search_q": search_q,
                "kpis": kpis,
                "rows": rows,
            },
        )

    def post(self, request):
        action = request.POST.get("action") or "send_one"
        year, month = _parse_year_month(request.POST.get("month"), self._default_report_date())
        is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

        if action == "send_all":
            if not request.user.is_manager:
                raise PermissionDenied("Only Managers can trigger bulk monthly parent WhatsApp sends.")
            summary = auto_send_monthly_parent_attendance(
                year,
                month,
                sent_by=request.user,
                skip_already_sent=True,
                force=True,
            )
            if summary["sent"] > 0:
                messages.success(
                    request,
                    f"Sent monthly attendance to {summary['sent']} parent(s) "
                    f"(skipped {summary['skipped_already_sent']} already sent, "
                    f"{summary['skipped_no_phone']} without guardian phone, "
                    f"{summary['skipped_no_attendance']} with no records).",
                )
            elif summary["failed"] > 0:
                messages.error(request, f"Failed to send {summary['failed']} message(s). Check WhatsApp Logs.")
            else:
                messages.info(request, "No pending parents to send for this month.")
            return redirect(request.get_full_path())

        student = get_object_or_404(Student, pk=request.POST.get("student_id"))
        result = send_monthly_attendance_to_parent(
            student,
            year=year,
            month=month,
            sent_by=request.user,
        )

        if is_ajax:
            return JsonResponse(result, status=200 if result.get("ok") else 400)

        if result.get("ok"):
            if result.get("provider") == "wa_me" and result.get("wa_url"):
                return redirect(result["wa_url"])
            messages.success(request, f"Monthly attendance report sent to {student.name}'s parent.")
        else:
            messages.error(request, result.get("error") or "Could not send monthly attendance report.")

        return redirect(request.get_full_path())