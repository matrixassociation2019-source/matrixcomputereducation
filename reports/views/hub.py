from collections import OrderedDict
from datetime import datetime
from decimal import Decimal
from django.db.models import Count, Q, Sum
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from accounts.mixins import RoleRequiredMixin
from exams.models import StudentExam, TrainerFeeHandover
from students.models import Installment, InstallmentSchedule, Student, StudentCourse

from ..utils import (
    get_installment_meta,
    get_last_n_month_starts,
    get_reports_allowed_roles,
)


class ReportsHubView(RoleRequiredMixin, View):
    """
    Central /reports/ Interactive Analytics Hub.
    - Manager: Full institute records & all report modules.
    - Counsellor: Strictly own students, collections, and overdue dues.
    - Trainer: Strictly own students, exam pass rates, and ₹250 settlement.
    """
    template_name = "reports/hub.html"
    allowed_roles = get_reports_allowed_roles()

    def get(self, request):
        user = request.user
        today = timezone.localdate()
        month_start = today.replace(day=1)

        is_manager = user.is_manager
        is_counsellor_only = user.is_counsellor and not is_manager
        is_trainer_only = user.is_trainer and not (is_manager or user.is_counsellor)

        months_count = 12 if request.GET.get("months") == "12" else 6
        month_starts = get_last_n_month_starts(today, n=months_count)
        window_start = month_starts[0]

        context = {
            "today": today,
            "months_count": months_count,
            "is_manager": is_manager,
            "is_counsellor_only": is_counsellor_only,
            "is_trainer_only": is_trainer_only,
            "scope_label": (
                "Full Institute Records (Manager View)"
                if is_manager
                else f"My Records Only ({user.get_full_name() or user.username})"
            ),
        }

        if is_trainer_only:
            context.update(self._build_trainer_context(user))
        else:
            context.update(
                self._build_finance_and_academic_context(
                    user=user,
                    is_manager=is_manager,
                    today=today,
                    month_start=month_start,
                    month_starts=month_starts,
                    window_start=window_start,
                )
            )

        return render(request, self.template_name, context)

    def _build_finance_and_academic_context(self, user, is_manager, today, month_start, month_starts, window_start):
        meta = get_installment_meta(Installment)
        date_field = meta["date_field"]
        date_lookup = meta["date_lookup"]
        mode_field = meta["mode_field"]
        amount_field = meta["amount_field"]

        # 1. Base Querysets (Scoped by Role)
        inst_qs = Installment.objects.select_related("student")
        exam_paid_qs = StudentExam.objects.filter(
            exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER,
            fee_collected_date__gte=window_start,
        ).exclude(status=StudentExam.Status.CANCELLED)
        active_students = Student.objects.filter(status="ACTIVE")
        enrollments_qs = StudentCourse.objects.select_related("course")
        overdue_qs = InstallmentSchedule.objects.exclude(status__in=["PAID", "CANCELLED"]).filter(
            student__status="ACTIVE", due_date__lt=today
        )

        if not is_manager:
            inst_qs = inst_qs.filter(student__counsellor=user)
            exam_paid_qs = exam_paid_qs.filter(student_course__student__counsellor=user)
            active_students = active_students.filter(counsellor=user)
            enrollments_qs = enrollments_qs.filter(student__counsellor=user)
            overdue_qs = overdue_qs.filter(student__counsellor=user)

        if date_lookup:
            inst_window_qs = inst_qs.filter(**{f"{date_lookup}__gte": window_start})
        else:
            inst_window_qs = inst_qs

        # 2. Monthly Revenue Trend (Main Course Fees vs. Separate Exam Fees)
        month_buckets = OrderedDict(
            (m.strftime("%Y-%m"), {"label": m.strftime("%b %Y"), "main": 0.0, "exam": 0.0})
            for m in month_starts
        )
        mode_totals = {}
        this_month_main = Decimal("0.00")
        this_month_exam = Decimal("0.00")

        for inst in inst_window_qs:
            amt = getattr(inst, amount_field) or Decimal("0.00")
            raw_dt = getattr(inst, date_field) if date_field else today
            rec_date = raw_dt.date() if isinstance(raw_dt, datetime) else (raw_dt or today)
            ym = rec_date.strftime("%Y-%m")
            if ym in month_buckets:
                month_buckets[ym]["main"] += float(amt)

            if rec_date >= month_start:
                this_month_main += amt
                mode_label = (
                    getattr(inst, f"get_{mode_field}_display")()
                    if mode_field and hasattr(inst, f"get_{mode_field}_display")
                    else (getattr(inst, mode_field, "") or "Unspecified")
                )
                mode_totals[mode_label] = mode_totals.get(mode_label, 0.0) + float(amt)

        for ex in exam_paid_qs:
            amt = ex.exam_fee or Decimal("0.00")
            rec_date = ex.fee_collected_date or today
            ym = rec_date.strftime("%Y-%m")
            if ym in month_buckets:
                month_buckets[ym]["exam"] += float(amt)

            if rec_date >= month_start:
                this_month_exam += amt
                mode_label = ex.get_exam_fee_mode_display() if ex.exam_fee_mode else "Unspecified"
                mode_totals[mode_label] = mode_totals.get(mode_label, 0.0) + float(amt)

        # 3. Top Enrolled Courses (Active + Completed)
        top_courses = list(
            enrollments_qs.exclude(status="DROPPED")
            .values("course__code", "course__name")
            .annotate(total=Count("id"))
            .order_by("-total")[:8]
        )

        # 4. Enrollment Status Breakdown
        status_counts_raw = enrollments_qs.values("status").annotate(total=Count("id"))
        status_label_map = dict(StudentCourse._meta.get_field("status").choices)
        status_labels = [status_label_map.get(r["status"], r["status"]) for r in status_counts_raw]
        status_values = [r["total"] for r in status_counts_raw]

        # 5. KPI Summary
        pending_main = sum((s.remaining_fee for s in active_students if s.remaining_fee > 0), Decimal("0.00"))
        overdue_agg = overdue_qs.aggregate(total=Sum("amount"), count=Count("id"))

        kpis = {
            "month_revenue": this_month_main + this_month_exam,
            "month_main": this_month_main,
            "month_exam": this_month_exam,
            "active_students": active_students.count(),
            "pending_receivables": pending_main,
            "overdue_count": overdue_agg["count"] or 0,
            "overdue_amount": overdue_agg["total"] or Decimal("0.00"),
        }

        if is_manager:
            taken_total = StudentExam.objects.filter(
                exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER
            ).exclude(status=StudentExam.Status.CANCELLED).aggregate(total=Sum("exam_fee"))["total"] or Decimal("0.00")
            given_total = TrainerFeeHandover.objects.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
            kpis["pending_with_trainers"] = taken_total - given_total

        charts_data = {
            "mode": "finance",
            "revenue": {
                "labels": [b["label"] for b in month_buckets.values()],
                "main": [round(b["main"], 2) for b in month_buckets.values()],
                "exam": [round(b["exam"], 2) for b in month_buckets.values()],
            },
            "payment_modes": {
                "labels": list(mode_totals.keys()) or ["No Receipts This Month"],
                "values": [round(v, 2) for v in mode_totals.values()] or [0],
            },
            "top_courses": {
                "labels": [c["course__code"] or c["course__name"] for c in top_courses],
                "values": [c["total"] for c in top_courses],
            },
            "enrollment_status": {
                "labels": status_labels,
                "values": status_values,
            },
        }
        return {"kpis": kpis, "charts_data": charts_data}

    def _build_trainer_context(self, user):
        my_enrollments = StudentCourse.objects.filter(trainer=user).select_related("course")
        active_count = my_enrollments.filter(status="ACTIVE").count()
        completed_count = my_enrollments.filter(status="COMPLETED").count()

        my_exams = StudentExam.objects.filter(
            Q(student_course__trainer=user) | Q(session__assigned_trainer=user)
        ).filter(status=StudentExam.Status.COMPLETED).distinct()
        passed_count = my_exams.filter(is_passed=True).count()
        failed_count = my_exams.filter(is_passed=False).count()
        total_graded = passed_count + failed_count
        pass_rate = round((passed_count / total_graded) * 100, 1) if total_graded else 0.0

        taken = StudentExam.objects.filter(
            exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER,
            fee_collected_by=user,
        ).exclude(status=StudentExam.Status.CANCELLED).aggregate(total=Sum("exam_fee"))["total"] or Decimal("0.00")
        given = TrainerFeeHandover.objects.filter(trainer=user).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

        top_courses = list(
            my_enrollments.exclude(status="DROPPED")
            .values("course__code")
            .annotate(total=Count("id"))
            .order_by("-total")[:8]
        )
        status_counts_raw = my_enrollments.values("status").annotate(total=Count("id"))
        status_label_map = dict(StudentCourse._meta.get_field("status").choices)

        kpis = {
            "active_students": active_count,
            "completed_students": completed_count,
            "exam_pass_rate": pass_rate,
            "exams_passed": passed_count,
            "exams_total": total_graded,
            "pending_handover": taken - given,
            "taken_total": taken,
            "given_total": given,
        }
        charts_data = {
            "mode": "trainer",
            "top_courses": {
                "labels": [c["course__code"] for c in top_courses],
                "values": [c["total"] for c in top_courses],
            },
            "enrollment_status": {
                "labels": [status_label_map.get(r["status"], r["status"]) for r in status_counts_raw],
                "values": [r["total"] for r in status_counts_raw],
            },
            "exam_results": {
                "labels": ["Passed", "Failed"],
                "values": [passed_count, failed_count],
            },
        }
        return {"kpis": kpis, "charts_data": charts_data}