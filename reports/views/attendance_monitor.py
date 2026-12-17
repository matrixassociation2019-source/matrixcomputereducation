from datetime import timedelta
from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices
from attendance.models import Attendance
from centers.models import Center
from students.models import StudentCourse

from ..utils import build_csv_response, parse_date


class DailyAttendanceMonitorView(RoleRequiredMixin, View):
    """
    Daily Attendance Monitor & Unmarked Attendance Tracker.
    - Manager: Full institute KPIs, trainer compliance table (click trainer -> view students),
      center/batch filters, interactive charts, and CSV export.
    - Trainer: Strictly own students' KPIs, own unmarked alerts pinned at top, and CSV export.
    """
    template_name = "reports/attendance_monitor.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.TRAINER]

    def get(self, request):
        user = request.user
        is_manager = user.is_manager
        today = timezone.localdate()

        selected_date = parse_date(request.GET.get("date"), today)
        is_sunday = selected_date.weekday() == 6

        center_id = request.GET.get("center") or ""
        batch_id = request.GET.get("batch") or ""
        only_unmarked = request.GET.get("only_unmarked") == "1"
        student_status_filter = request.GET.get("st_filter") or ""

        # Strict role scoping: Trainers can ONLY view their own records
        selected_trainer_key = (
            (request.GET.get("trainer") or "") if is_manager else str(user.pk)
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
        ).select_related("student", "course", "trainer", "center", "batch")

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
        # Clean priority so every student lands in one clear bucket on KPI cards
        absent_only_ids = absent_ids - came_today_ids
        leave_only_ids = leave_ids - came_today_ids - absent_only_ids
        holiday_only_ids = holiday_ids - came_today_ids - absent_only_ids - leave_only_ids

        # Unmarked: active enrollments with NO attendance row for selected_date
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
                    if att.marked_by
                    else "—"
                ),
            })

        trainer_rows = list(trainer_map.values())
        if only_unmarked:
            trainer_rows = [r for r in trainer_rows if r["unmarked"] > 0]
        # Highest unmarked count always floats to the top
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
                # Export all unmarked enrollments across trainers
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