from decimal import Decimal
from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices, User
from exams.models import StudentExam, TrainerFeeHandover
from students.models import StudentCourse

from ..utils import build_csv_response, get_attendance_rates, parse_date


class TrainerPerformanceReportView(RoleRequiredMixin, View):
    """
    Trainer Performance Report:
    - Manager: All trainers + trainer/date filters.
    - Trainer: Strictly own metrics only.
    Metrics: Active vs Completed students, Attendance rate of trainer's students,
             Exam Pass Rate, and ₹250 Exam Fee Settlement (Taken / Given / Pending).
    """
    template_name = "reports/trainers.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.TRAINER]

    def get(self, request):
        user = request.user
        is_manager = user.is_manager
        today = timezone.localdate()

        trainer_id = (request.GET.get("trainer") or "") if is_manager else str(user.pk)
        start_date = parse_date(request.GET.get("start_date"), None)
        end_date = parse_date(request.GET.get("end_date"), None)

        all_trainers = User.objects.filter(
            groups__name__in=[RoleChoices.TRAINER, RoleChoices.EXAM_MANAGER, RoleChoices.MANAGER],
            is_active=True,
        ).distinct().order_by("first_name", "username")

        target_trainers = all_trainers.filter(pk=trainer_id) if trainer_id else all_trainers

        # 1. Enrollments grouped by trainer
        sc_qs = StudentCourse.objects.filter(trainer__in=target_trainers).select_related("trainer", "student", "course")
        by_student_att, by_sc_att = get_attendance_rates(start_date=start_date, end_date=end_date)

        # 2. Completed Exams (Pass Rate)
        exam_qs = StudentExam.objects.filter(status=StudentExam.Status.COMPLETED).select_related(
            "student_course", "session"
        )
        if start_date:
            exam_qs = exam_qs.filter(session__exam_date__gte=start_date)
        if end_date:
            exam_qs = exam_qs.filter(session__exam_date__lte=end_date)

        # 3. ₹250 Exam Fee Settlement
        collected_qs = StudentExam.objects.filter(
            exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER,
            fee_collected_by__in=target_trainers,
        ).exclude(status=StudentExam.Status.CANCELLED)
        handover_qs = TrainerFeeHandover.objects.filter(trainer__in=target_trainers)

        if start_date:
            collected_qs = collected_qs.filter(fee_collected_date__gte=start_date)
            handover_qs = handover_qs.filter(handover_date__gte=start_date)
        if end_date:
            collected_qs = collected_qs.filter(fee_collected_date__lte=end_date)
            handover_qs = handover_qs.filter(handover_date__lte=end_date)

        # Aggregate per trainer
        stats_map = {}
        for t in target_trainers:
            stats_map[t.pk] = {
                "trainer": t,
                "name": t.get_full_name() or t.username,
                "active": 0,
                "completed": 0,
                "pending_start": 0,
                "on_hold": 0,
                "dropped": 0,
                "overdue_courses": 0,
                "att_present": 0,
                "att_total": 0,
                "exams_passed": 0,
                "exams_failed": 0,
                "fee_taken": Decimal("0.00"),
                "fee_given": Decimal("0.00"),
                "fee_students": 0,
            }

        for sc in sc_qs:
            row = stats_map.get(sc.trainer_id)
            if not row:
                continue
            if sc.status == "ACTIVE":
                row["active"] += 1
            elif sc.status == "COMPLETED":
                row["completed"] += 1
            elif sc.status == "PENDING":
                row["pending_start"] += 1
            elif sc.status == "ON_HOLD":
                row["on_hold"] += 1
            elif sc.status == "DROPPED":
                row["dropped"] += 1

            if getattr(sc, "is_overdue", False):
                row["overdue_courses"] += 1

            att = by_sc_att.get(sc.pk) or by_student_att.get(sc.student_id)
            if att:
                row["att_present"] += att["present"]
                row["att_total"] += att["total"]

        for ex in exam_qs:
            # Credit pass/fail to the student's course trainer (or session trainer if course trainer unset)
            t_id = ex.student_course.trainer_id or ex.session.assigned_trainer_id
            row = stats_map.get(t_id)
            if not row:
                continue
            if ex.is_passed:
                row["exams_passed"] += 1
            else:
                row["exams_failed"] += 1

        for ex in collected_qs:
            row = stats_map.get(ex.fee_collected_by_id)
            if row:
                row["fee_taken"] += ex.exam_fee or Decimal("0.00")
                row["fee_students"] += 1

        for h in handover_qs:
            row = stats_map.get(h.trainer_id)
            if row:
                row["fee_given"] += h.amount or Decimal("0.00")

        rows = []
        totals = {
            "active": 0,
            "completed": 0,
            "exams_passed": 0,
            "exams_total": 0,
            "att_present": 0,
            "att_total": 0,
            "fee_taken": Decimal("0.00"),
            "fee_given": Decimal("0.00"),
            "fee_pending": Decimal("0.00"),
        }

        for r in stats_map.values():
            graded = r["exams_passed"] + r["exams_failed"]
            r["exams_total"] = graded
            r["pass_rate"] = round((r["exams_passed"] / graded) * 100, 1) if graded else None
            r["attendance_rate"] = round((r["att_present"] / r["att_total"]) * 100, 1) if r["att_total"] else None
            r["fee_pending"] = r["fee_taken"] - r["fee_given"]

            has_activity = (
                r["active"] or r["completed"] or r["pending_start"] or graded or r["fee_taken"] or r["fee_given"]
            )
            if not has_activity and is_manager and not trainer_id:
                continue

            rows.append(r)
            totals["active"] += r["active"]
            totals["completed"] += r["completed"]
            totals["exams_passed"] += r["exams_passed"]
            totals["exams_total"] += graded
            totals["att_present"] += r["att_present"]
            totals["att_total"] += r["att_total"]
            totals["fee_taken"] += r["fee_taken"]
            totals["fee_given"] += r["fee_given"]
            totals["fee_pending"] += r["fee_pending"]

        rows.sort(key=lambda x: (x["active"], x["completed"]), reverse=True)
        totals["avg_pass_rate"] = (
            round((totals["exams_passed"] / totals["exams_total"]) * 100, 1) if totals["exams_total"] else 0.0
        )
        totals["avg_attendance_rate"] = (
            round((totals["att_present"] / totals["att_total"]) * 100, 1) if totals["att_total"] else 0.0
        )

        if request.GET.get("export") == "csv":
            csv_rows = [
                [
                    r["name"],
                    r["active"],
                    r["completed"],
                    r["overdue_courses"],
                    f"{r['attendance_rate']}%" if r["attendance_rate"] is not None else "N/A",
                    f"{r['exams_passed']}/{r['exams_total']}",
                    f"{r['pass_rate']}%" if r["pass_rate"] is not None else "N/A",
                    f"{r['fee_taken']:.2f}",
                    f"{r['fee_given']:.2f}",
                    f"{r['fee_pending']:.2f}",
                ]
                for r in rows
            ]
            return build_csv_response(
                filename=f"matrix_trainer_report_{today}.csv",
                headers=[
                    "Trainer", "Active Students", "Completed Courses", "Overdue Courses",
                    "Student Attendance Rate", "Exams Passed/Total", "Exam Pass Rate",
                    "Exam Fee Taken (INR)", "Given to Manager (INR)", "Pending with Trainer (INR)",
                ],
                rows=csv_rows,
            )

        charts_data = {
            "labels": [r["name"] for r in rows],
            "active": [r["active"] for r in rows],
            "completed": [r["completed"] for r in rows],
            "pass_rate": [r["pass_rate"] or 0 for r in rows],
            "attendance_rate": [r["attendance_rate"] or 0 for r in rows],
            "fee_given": [float(r["fee_given"]) for r in rows],
            "fee_pending": [float(max(r["fee_pending"], Decimal("0.00"))) for r in rows],
        }

        return render(
            request,
            self.template_name,
            {
                "is_manager": is_manager,
                "trainers": all_trainers if is_manager else [],
                "selected_trainer": trainer_id if is_manager else "",
                "start_date": request.GET.get("start_date", ""),
                "end_date": request.GET.get("end_date", ""),
                "rows": rows,
                "totals": totals,
                "charts_data": charts_data,
            },
        )