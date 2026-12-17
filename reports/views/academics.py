from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices
from centers.models import Center
from courses.models import Course
from students.models import StudentCourse

from ..utils import build_csv_response, resolve_field


class CoursesBatchesReportView(RoleRequiredMixin, View):
    """
    Courses & Batches Utilization Report:
    - Manager: Full institute courses, batches, seat utilization, and enrollments.
    - Trainer: Scoped to enrollments/batches assigned to that trainer.
    - Counsellor: Scoped to enrollments of that counsellor's students.
    """
    template_name = "reports/courses_batches.html"
    allowed_roles = [
        RoleChoices.MANAGER,
        RoleChoices.BATCH_MANAGER,
        RoleChoices.COURSE_MANAGER,
        RoleChoices.TRAINER,
        RoleChoices.COUNSELLOR,
    ]

    def _get_batch_capacity(self, batch, batch_cap_field, center_cap_field):
        if batch_cap_field:
            val = getattr(batch, batch_cap_field, None)
            if val:
                return int(val)
        center = getattr(batch, "center", None)
        if center and center_cap_field:
            val = getattr(center, center_cap_field, None)
            if val:
                return int(val)
        return 0

    def get(self, request):
        user = request.user
        today = timezone.localdate()
        is_full_access = user.is_manager or user.is_batch_manager or user.is_course_manager

        course_id = request.GET.get("course") or ""
        center_id = request.GET.get("center") or ""
        status_filter = request.GET.get("status") or ""
        q = (request.GET.get("q") or "").strip()

        # 1. Scoped StudentCourse Queryset
        sc_qs = StudentCourse.objects.select_related("student", "course", "center", "batch", "trainer")
        if not is_full_access:
            role_q = Q()
            if user.is_trainer:
                role_q |= Q(trainer=user)
            if user.is_counsellor:
                role_q |= Q(student__counsellor=user)
            sc_qs = sc_qs.filter(role_q).distinct()

        if course_id:
            sc_qs = sc_qs.filter(course_id=course_id)
        if center_id:
            sc_qs = sc_qs.filter(center_id=center_id)

        # 2. Course-Wise Completion / Dropout Stats
        course_map = {}
        for sc in sc_qs:
            c = sc.course
            row = course_map.setdefault(
                c.pk,
                {
                    "course": c,
                    "code": c.code,
                    "name": c.name,
                    "total": 0,
                    "active": 0,
                    "pending": 0,
                    "on_hold": 0,
                    "completed": 0,
                    "dropped": 0,
                },
            )
            row["total"] += 1
            if sc.status == "ACTIVE":
                row["active"] += 1
            elif sc.status == "PENDING":
                row["pending"] += 1
            elif sc.status == "ON_HOLD":
                row["on_hold"] += 1
            elif sc.status == "COMPLETED":
                row["completed"] += 1
            elif sc.status == "DROPPED":
                row["dropped"] += 1

        course_rows = []
        total_enrollments = 0
        total_completed = 0
        total_dropped = 0
        total_active = 0

        for r in course_map.values():
            r["completion_rate"] = round((r["completed"] / r["total"]) * 100, 1) if r["total"] else 0.0
            r["dropout_rate"] = round((r["dropped"] / r["total"]) * 100, 1) if r["total"] else 0.0
            course_rows.append(r)
            total_enrollments += r["total"]
            total_completed += r["completed"]
            total_dropped += r["dropped"]
            total_active += r["active"]

        course_rows.sort(key=lambda x: x["total"], reverse=True)

        # 3. Batch Seat Utilization % & Free Slots
        BatchModel = StudentCourse._meta.get_field("batch").related_model
        batch_cap_field = resolve_field(BatchModel, "max_seats", "capacity", "seat_capacity", "total_seats", "seats")
        center_cap_field = resolve_field(Center, "total_seats", "seat_capacity", "max_seats", "capacity", "seats")
        batch_has_center = resolve_field(BatchModel, "center") is not None
        batch_has_active = resolve_field(BatchModel, "is_active") is not None

        batches_qs = BatchModel.objects.all()
        if batch_has_center:
            batches_qs = batches_qs.select_related("center")
            if center_id:
                batches_qs = batches_qs.filter(center_id=center_id)
        if batch_has_active:
            batches_qs = batches_qs.filter(is_active=True)

        # Active seat occupancy counts from institute-wide active enrollments
        active_by_batch = {}
        active_sc_qs = StudentCourse.objects.filter(status="ACTIVE", batch__isnull=False)
        if not is_full_access and user.is_trainer:
            active_sc_qs = active_sc_qs.filter(trainer=user)
        elif not is_full_access and user.is_counsellor:
            active_sc_qs = active_sc_qs.filter(student__counsellor=user)

        for sc in active_sc_qs.only("batch_id"):
            active_by_batch[sc.batch_id] = active_by_batch.get(sc.batch_id, 0) + 1

        batch_rows = []
        total_seats_sum = 0
        total_occupied_sum = 0

        for b in batches_qs:
            occupied = active_by_batch.get(b.pk, 0)
            if not is_full_access and occupied == 0:
                continue
            capacity = self._get_batch_capacity(b, batch_cap_field, center_cap_field)
            free_slots = max(capacity - occupied, 0) if capacity else None
            util_pct = round((occupied / capacity) * 100, 1) if capacity else None
            center_name = b.center.name if batch_has_center and getattr(b, "center", None) else "—"
            time_str = (
                f"{b.start_time.strftime('%I:%M %p')}–{b.end_time.strftime('%I:%M %p')}"
                if getattr(b, "start_time", None) and getattr(b, "end_time", None)
                else "—"
            )
            batch_rows.append({
                "batch": b,
                "name": b.name,
                "center": center_name,
                "timing": time_str,
                "capacity": capacity,
                "occupied": occupied,
                "free_slots": free_slots,
                "util_pct": util_pct,
                "is_overbooked": bool(capacity and occupied > capacity),
            })
            total_seats_sum += capacity
            total_occupied_sum += occupied

        batch_rows.sort(key=lambda x: (x["util_pct"] or 0, x["occupied"]), reverse=True)

        # 4. Filterable Enrolled Students Course List
        enrolled_qs = sc_qs.order_by("-start_date", "student__name")
        if status_filter:
            enrolled_qs = enrolled_qs.filter(status=status_filter)
        if q:
            enrolled_qs = enrolled_qs.filter(
                Q(student__name__icontains=q)
                | Q(student__mobile_no__icontains=q)
                | Q(course__name__icontains=q)
                | Q(course__code__icontains=q)
            )

        export_type = request.GET.get("export") or ""
        if export_type == "courses_csv":
            return build_csv_response(
                filename=f"matrix_courses_report_{today}.csv",
                headers=["Course Code", "Course Name", "Total", "Active", "Pending", "On Hold", "Completed", "Dropped", "Completion %", "Dropout %"],
                rows=[
                    [r["code"], r["name"], r["total"], r["active"], r["pending"], r["on_hold"], r["completed"], r["dropped"], f"{r['completion_rate']}%", f"{r['dropout_rate']}%"]
                    for r in course_rows
                ],
            )
        if export_type == "batches_csv":
            return build_csv_response(
                filename=f"matrix_batches_utilization_{today}.csv",
                headers=["Batch", "Center", "Timing", "Seat Capacity", "Occupied Seats", "Free Slots", "Utilization %"],
                rows=[
                    [
                        r["name"], r["center"], r["timing"], r["capacity"] or "N/A",
                        r["occupied"], r["free_slots"] if r["free_slots"] is not None else "N/A",
                        f"{r['util_pct']}%" if r["util_pct"] is not None else "N/A",
                    ]
                    for r in batch_rows
                ],
            )
        if export_type == "enrolled_csv":
            return build_csv_response(
                filename=f"matrix_enrolled_courses_list_{today}.csv",
                headers=["Student ID", "Student Name", "Mobile", "Course", "Center", "Batch", "Trainer", "Status", "Start Date", "Expected End"],
                rows=[
                    [
                        sc.student.short_id,
                        sc.student.name,
                        sc.student.mobile_no,
                        f"{sc.course.code} - {sc.course.name}",
                        sc.center.name if sc.center else "TBD",
                        sc.batch.name if sc.batch else "TBD",
                        (sc.trainer.get_full_name() or sc.trainer.username) if sc.trainer else "Unassigned",
                        sc.get_status_display(),
                        sc.start_date.strftime("%Y-%m-%d") if sc.start_date else "",
                        sc.expected_end_date.strftime("%Y-%m-%d") if getattr(sc, "expected_end_date", None) else "",
                    ]
                    for sc in enrolled_qs
                ],
            )

        summary = {
            "total_enrollments": total_enrollments,
            "active_enrollments": total_active,
            "completion_rate": round((total_completed / total_enrollments) * 100, 1) if total_enrollments else 0.0,
            "dropout_rate": round((total_dropped / total_enrollments) * 100, 1) if total_enrollments else 0.0,
            "total_seats": total_seats_sum,
            "occupied_seats": total_occupied_sum,
            "free_slots": max(total_seats_sum - total_occupied_sum, 0) if total_seats_sum else 0,
            "overall_utilization": round((total_occupied_sum / total_seats_sum) * 100, 1) if total_seats_sum else 0.0,
        }

        charts_data = {
            "courses": {
                "labels": [r["code"] for r in course_rows[:10]],
                "active": [r["active"] for r in course_rows[:10]],
                "completed": [r["completed"] for r in course_rows[:10]],
                "dropped": [r["dropped"] for r in course_rows[:10]],
            },
            "batches": {
                "labels": [f"{r['name']} ({r['center']})" if r["center"] != "—" else r["name"] for r in batch_rows[:10]],
                "occupied": [r["occupied"] for r in batch_rows[:10]],
                "free": [r["free_slots"] or 0 for r in batch_rows[:10]],
            },
        }

        return render(
            request,
            self.template_name,
            {
                "is_full_access": is_full_access,
                "courses": Course.objects.filter(is_active=True).order_by("name"),
                "centers": Center.objects.filter(is_active=True).order_by("name"),
                "status_choices": StudentCourse._meta.get_field("status").choices,
                "selected_course": course_id,
                "selected_center": center_id,
                "selected_status": status_filter,
                "q": q,
                "summary": summary,
                "course_rows": course_rows,
                "batch_rows": batch_rows,
                "enrolled_list": enrolled_qs[:150],
                "enrolled_total": enrolled_qs.count(),
                "charts_data": charts_data,
            },
        )