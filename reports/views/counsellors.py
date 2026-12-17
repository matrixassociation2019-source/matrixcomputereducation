from datetime import datetime
from decimal import Decimal
from django.db import models
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices, User
from exams.models import StudentExam
from students.models import Installment, InstallmentSchedule, Student

from ..utils import (
    build_csv_response,
    get_installment_meta,
    get_preset_range,
    get_student_fee_totals,
    parse_date,
    resolve_field,
)


class CounsellorPerformanceReportView(RoleRequiredMixin, View):
    """
    Counsellor Performance Report:
    - Manager: All counsellors + date range & counsellor filters.
    - Counsellor: Strictly own admissions, collections, receivables, and recovery %.
    """
    template_name = "reports/counsellors.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR]

    def get(self, request):
        user = request.user
        is_manager = user.is_manager
        today = timezone.localdate()
        preset = request.GET.get("preset") or ""

        if preset in ("today", "week", "month", "year"):
            start_date, end_date = get_preset_range(preset, today)
        else:
            default_start, default_end = get_preset_range("month", today)
            start_date = parse_date(request.GET.get("start_date"), default_start)
            end_date = parse_date(request.GET.get("end_date"), default_end)
            if not request.GET.get("start_date") and not request.GET.get("end_date"):
                preset = "month"

        counsellor_id = (request.GET.get("counsellor") or "") if is_manager else str(user.pk)

        all_counsellors = User.objects.filter(
            groups__name__in=[RoleChoices.COUNSELLOR, RoleChoices.MANAGER],
            is_active=True,
        ).distinct().order_by("first_name", "username")
        target_counsellors = all_counsellors.filter(pk=counsellor_id) if counsellor_id else all_counsellors

        # Resolve admission date field safely
        adm_date_field = resolve_field(Student, "admission_date", "created_at", "joined_on")
        is_adm_dt = bool(
            adm_date_field and isinstance(Student._meta.get_field(adm_date_field), models.DateTimeField)
        )

        # Build counsellor buckets
        c_map = {}
        for c in target_counsellors:
            c_map[c.pk] = {
                "counsellor": c,
                "name": c.get_full_name() or c.username,
                "admissions_in_range": 0,
                "active_students": 0,
                "total_students": 0,
                "total_billed": Decimal("0.00"),
                "total_paid_lifetime": Decimal("0.00"),
                "remaining_receivables": Decimal("0.00"),
                "collected_main_range": Decimal("0.00"),
                "collected_exam_range": Decimal("0.00"),
                "overdue_count": 0,
                "overdue_amount": Decimal("0.00"),
            }

        # 1. Students & Portfolio Recovery %
        students_qs = Student.objects.filter(counsellor__in=target_counsellors)
        for s in students_qs:
            row = c_map.get(s.counsellor_id)
            if not row:
                continue
            row["total_students"] += 1
            if s.status == "ACTIVE":
                row["active_students"] += 1

            total_fee, paid_fee, rem_fee = get_student_fee_totals(s)
            row["total_billed"] += total_fee
            row["total_paid_lifetime"] += paid_fee
            if s.status == "ACTIVE" and rem_fee > 0:
                row["remaining_receivables"] += rem_fee

            if adm_date_field:
                raw_d = getattr(s, adm_date_field)
                d = raw_d.date() if isinstance(raw_d, datetime) else raw_d
                if d and start_date <= d <= end_date:
                    row["admissions_in_range"] += 1

        # 2. Collections Inside Date Range (Main + Separate Exam)
        meta = get_installment_meta(Installment)
        inst_qs = Installment.objects.filter(student__counsellor__in=target_counsellors).select_related("student")
        if meta["date_lookup"]:
            inst_qs = inst_qs.filter(
                **{f"{meta['date_lookup']}__gte": start_date, f"{meta['date_lookup']}__lte": end_date}
            )
        for inst in inst_qs:
            row = c_map.get(inst.student.counsellor_id)
            if row:
                row["collected_main_range"] += getattr(inst, meta["amount_field"]) or Decimal("0.00")

        exam_qs = StudentExam.objects.filter(
            exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER,
            fee_collected_date__gte=start_date,
            fee_collected_date__lte=end_date,
            student_course__student__counsellor__in=target_counsellors,
        ).exclude(status=StudentExam.Status.CANCELLED).select_related("student_course__student")
        for ex in exam_qs:
            row = c_map.get(ex.student_course.student.counsellor_id)
            if row:
                row["collected_exam_range"] += ex.exam_fee or Decimal("0.00")

        # 3. Overdue Installments
        overdue_qs = InstallmentSchedule.objects.exclude(status__in=["PAID", "CANCELLED"]).filter(
            student__status="ACTIVE",
            student__counsellor__in=target_counsellors,
            due_date__lt=today,
        ).select_related("student")
        for sch in overdue_qs:
            row = c_map.get(sch.student.counsellor_id)
            if row:
                row["overdue_count"] += 1
                row["overdue_amount"] += sch.amount or Decimal("0.00")

        # Finalize rows & totals
        rows = []
        totals = {
            "admissions_in_range": 0,
            "active_students": 0,
            "collected_range": Decimal("0.00"),
            "remaining_receivables": Decimal("0.00"),
            "overdue_amount": Decimal("0.00"),
            "total_billed": Decimal("0.00"),
            "total_paid_lifetime": Decimal("0.00"),
        }

        for r in c_map.values():
            r["collected_range"] = r["collected_main_range"] + r["collected_exam_range"]
            r["recovery_pct"] = (
                round(float(r["total_paid_lifetime"] / r["total_billed"]) * 100, 1)
                if r["total_billed"] > 0
                else 0.0
            )
            has_data = r["total_students"] or r["collected_range"] > 0
            if not has_data and is_manager and not counsellor_id:
                continue
            rows.append(r)

            totals["admissions_in_range"] += r["admissions_in_range"]
            totals["active_students"] += r["active_students"]
            totals["collected_range"] += r["collected_range"]
            totals["remaining_receivables"] += r["remaining_receivables"]
            totals["overdue_amount"] += r["overdue_amount"]
            totals["total_billed"] += r["total_billed"]
            totals["total_paid_lifetime"] += r["total_paid_lifetime"]

        rows.sort(key=lambda x: (x["collected_range"], x["admissions_in_range"]), reverse=True)
        totals["overall_recovery_pct"] = (
            round(float(totals["total_paid_lifetime"] / totals["total_billed"]) * 100, 1)
            if totals["total_billed"] > 0
            else 0.0
        )

        if request.GET.get("export") == "csv":
            csv_rows = [
                [
                    r["name"],
                    r["admissions_in_range"],
                    r["active_students"],
                    f"{r['collected_main_range']:.2f}",
                    f"{r['collected_exam_range']:.2f}",
                    f"{r['collected_range']:.2f}",
                    f"{r['remaining_receivables']:.2f}",
                    r["overdue_count"],
                    f"{r['overdue_amount']:.2f}",
                    f"{r['recovery_pct']}%",
                ]
                for r in rows
            ]
            return build_csv_response(
                filename=f"matrix_counsellor_report_{start_date}_to_{end_date}.csv",
                headers=[
                    "Counsellor", "Admissions (Period)", "Active Students",
                    "Main Fees Collected", "Exam Fees Collected", "Total Collected (Period)",
                    "Pending Receivables", "Overdue Installments", "Overdue Amount", "Fee Recovery %",
                ],
                rows=csv_rows,
            )

        charts_data = {
            "labels": [r["name"] for r in rows],
            "collected": [float(r["collected_range"]) for r in rows],
            "pending": [float(r["remaining_receivables"]) for r in rows],
            "admissions": [r["admissions_in_range"] for r in rows],
            "recovery_pct": [r["recovery_pct"] for r in rows],
        }

        return render(
            request,
            self.template_name,
            {
                "is_manager": is_manager,
                "preset": preset,
                "start_date": start_date,
                "end_date": end_date,
                "counsellors": all_counsellors if is_manager else [],
                "selected_counsellor": counsellor_id if is_manager else "",
                "rows": rows,
                "totals": totals,
                "charts_data": charts_data,
            },
        )