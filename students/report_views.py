import csv
from datetime import datetime, timedelta
from decimal import Decimal

from django.db import models
from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices, User
from exams.models import StudentExam

from .models import Installment, InstallmentSchedule, Student


def _resolve_field(model, *candidates):
    """Safely resolves field names across minor schema variations without hardcoding."""
    existing = {f.name for f in model._meta.get_fields()}
    for name in candidates:
        if name in existing:
            return name
    return None


def _parse_date(val, fallback):
    try:
        return datetime.strptime(val, "%Y-%m-%d").date() if val else fallback
    except (ValueError, TypeError):
        return fallback


def _get_student_courses_label(student):
    codes = [sc.course.code for sc in student.enrollments.all() if sc.course_id]
    return ", ".join(codes) if codes else "—"


def _get_counsellor_label(student):
    if student.counsellor:
        return student.counsellor.get_full_name() or student.counsellor.username
    return "Unassigned"


def _get_preset_range(preset, today):
    if preset == "today":
        return today, today
    if preset == "week":
        return today - timedelta(days=today.weekday()), today
    if preset == "year":
        return today.replace(month=1, day=1), today
    return today.replace(day=1), today


class ManagerFinancialSummaryView(RoleRequiredMixin, View):
    """
    Manager-only Financial Summary & Daily Reconciliation Dashboard.
    Combines Main Course Fee Installments + Separate ₹250 Exam Fees.
    Grouped by Payment Mode and Counsellor (center-agnostic).
    Supports filter-aware Excel-ready CSV export via ?export=csv.
    """
    template_name = "students/report_finance.html"
    allowed_roles = [RoleChoices.MANAGER]

    def get(self, request):
        today = timezone.localdate()
        preset = request.GET.get("preset") or ""

        if preset in ("today", "week", "month", "year"):
            start_date, end_date = _get_preset_range(preset, today)
        else:
            default_start, default_end = _get_preset_range("month", today)
            start_date = _parse_date(request.GET.get("start_date"), default_start)
            end_date = _parse_date(request.GET.get("end_date"), default_end)
            if not request.GET.get("start_date") and not request.GET.get("end_date"):
                preset = "month"

        payment_mode = request.GET.get("mode") or ""
        counsellor_id = request.GET.get("counsellor") or ""

        # Resolve Installment field names dynamically
        inst_date_field = _resolve_field(Installment, "payment_date", "paid_on", "date", "created_at")
        inst_mode_field = _resolve_field(Installment, "payment_mode", "mode")
        inst_receipt_field = _resolve_field(Installment, "receipt_no", "receipt_number")
        inst_collector_field = _resolve_field(Installment, "received_by", "collected_by", "recorded_by", "created_by")
        inst_amount_field = _resolve_field(Installment, "amount", "amount_paid") or "amount"

        is_inst_datetime = (
            inst_date_field
            and isinstance(Installment._meta.get_field(inst_date_field), models.DateTimeField)
        )

        # 1. Query Main Course Fee Installments
        inst_qs = Installment.objects.select_related("student", "student__counsellor").prefetch_related(
            "student__enrollments__course"
        )
        if inst_collector_field:
            inst_qs = inst_qs.select_related(inst_collector_field)

        if inst_date_field:
            lookup = f"{inst_date_field}__date" if is_inst_datetime else inst_date_field
            inst_qs = inst_qs.filter(**{f"{lookup}__gte": start_date, f"{lookup}__lte": end_date})
        if payment_mode and inst_mode_field:
            inst_qs = inst_qs.filter(**{inst_mode_field: payment_mode})
        if counsellor_id:
            inst_qs = inst_qs.filter(student__counsellor_id=counsellor_id)

        # 2. Query Separate ₹250 Exam Fees Collected
        exam_qs = StudentExam.objects.filter(
            exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER,
            fee_collected_date__gte=start_date,
            fee_collected_date__lte=end_date,
        ).exclude(status=StudentExam.Status.CANCELLED).select_related(
            "student_course__student",
            "student_course__student__counsellor",
            "student_course__course",
            "exam_type",
            "fee_collected_by",
        )
        if payment_mode:
            exam_qs = exam_qs.filter(exam_fee_mode=payment_mode)
        if counsellor_id:
            exam_qs = exam_qs.filter(student_course__student__counsellor_id=counsellor_id)

        # 3. Build Unified Ledger + Mode & Counsellor Breakdowns
        ledger = []
        mode_map = {}
        counsellor_map = {}

        main_total = Decimal("0.00")
        exam_total = Decimal("0.00")

        def _add_tally(bucket_map, key, amount, is_exam=False):
            row = bucket_map.setdefault(
                key,
                {"label": key, "main": Decimal("0.00"), "exam": Decimal("0.00"), "total": Decimal("0.00"), "count": 0},
            )
            if is_exam:
                row["exam"] += amount
            else:
                row["main"] += amount
            row["total"] += amount
            row["count"] += 1

        for inst in inst_qs:
            amt = getattr(inst, inst_amount_field) or Decimal("0.00")
            raw_date = getattr(inst, inst_date_field) if inst_date_field else today
            rec_date = raw_date.date() if isinstance(raw_date, datetime) else raw_date
            mode_val = getattr(inst, inst_mode_field, "") if inst_mode_field else ""
            mode_display = (
                getattr(inst, f"get_{inst_mode_field}_display")()
                if inst_mode_field and hasattr(inst, f"get_{inst_mode_field}_display")
                else (mode_val or "Unspecified")
            )
            receipt_no = getattr(inst, inst_receipt_field, "") if inst_receipt_field else f"INST-{inst.pk}"
            collector = getattr(inst, inst_collector_field, None) if inst_collector_field else None
            counsellor_name = _get_counsellor_label(inst.student)

            main_total += amt
            _add_tally(mode_map, mode_display, amt, is_exam=False)
            _add_tally(counsellor_map, counsellor_name, amt, is_exam=False)

            ledger.append({
                "date": rec_date,
                "receipt_no": receipt_no or f"INST-{inst.pk}",
                "fee_type": "Main Course Fee",
                "student_id": inst.student.pk,
                "student_short_id": inst.student.short_id,
                "student_name": inst.student.name,
                "mobile": inst.student.mobile_no,
                "courses": _get_student_courses_label(inst.student),
                "counsellor": counsellor_name,
                "mode": mode_display,
                "amount": amt,
                "collected_by": (collector.get_full_name() or collector.username) if collector else "—",
            })

        for ex in exam_qs:
            amt = ex.exam_fee or Decimal("0.00")
            student = ex.student_course.student
            mode_display = ex.get_exam_fee_mode_display() if ex.exam_fee_mode else "Unspecified"
            counsellor_name = _get_counsellor_label(student)

            exam_total += amt
            _add_tally(mode_map, mode_display, amt, is_exam=True)
            _add_tally(counsellor_map, counsellor_name, amt, is_exam=True)

            ledger.append({
                "student_id": student.pk,
                "student_short_id": student.short_id,
                "student_name": student.name,
                "mobile": student.mobile_no,
                "courses": ex.student_course.course.code,
                "counsellor": counsellor_name,
                "mode": mode_display,
                "amount": amt,
                "collected_by": (collector.get_full_name() or collector.username) if collector else "—",
            })

        ledger.sort(key=lambda r: (r["date"] or today, r["receipt_no"]), reverse=True)

        # 4. CSV Export (matches active filters)
        if request.GET.get("export") == "csv":
            return self._export_csv(ledger, start_date, end_date)

        # 5. Overall Pending Receivables (Active Students Main Due + Pending Exam Fees)
        active_students = Student.objects.filter(status="ACTIVE")
        if counsellor_id:
            active_students = active_students.filter(counsellor_id=counsellor_id)

        pending_main_due = sum(
            (s.remaining_fee for s in active_students if s.remaining_fee > 0),
            Decimal("0.00"),
        )
        pending_exam_qs = StudentExam.objects.filter(
            exam_fee_status=StudentExam.FeeStatus.PENDING
        ).exclude(status=StudentExam.Status.CANCELLED)
        if counsellor_id:
            pending_exam_qs = pending_exam_qs.filter(student_course__student__counsellor_id=counsellor_id)

        pending_exam_due = pending_exam_qs.aggregate(total=Sum("exam_fee"))["total"] or Decimal("0.00")

        return render(
            request,
            self.template_name,
            {
                "preset": preset,
                "start_date": start_date,
                "end_date": end_date,
                "selected_mode": payment_mode,
                "selected_counsellor": counsellor_id,
                "counsellors": User.objects.filter(
                    groups__name__in=[RoleChoices.COUNSELLOR, RoleChoices.MANAGER], is_active=True
                ).distinct().order_by("first_name", "username"),
                "payment_modes": StudentExam.PaymentMode.choices,
                "kpis": {
                    "main_total": main_total,
                    "exam_total": exam_total,
                    "grand_total": main_total + exam_total,
                    "pending_main": pending_main_due,
                    "pending_exam": pending_exam_due,
                    "pending_total": pending_main_due + pending_exam_due,
                    "receipt_count": len(ledger),
                },
                "mode_breakdown": sorted(mode_map.values(), key=lambda x: x["total"], reverse=True),
                "counsellor_breakdown": sorted(counsellor_map.values(), key=lambda x: x["total"], reverse=True),
                "ledger": ledger,
            },
        )

    def _export_csv(self, ledger, start_date, end_date):
        filename = f"matrix_finance_ledger_{start_date}_to_{end_date}.csv"
        response = HttpResponse(content_type="text/csv; charset=utf-8-sig")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Date",
            "Receipt No",
            "Fee Type",
            "Student ID",
            "Student Name",
            "Mobile",
            "Course(s)",
            "Counsellor",
            "Payment Mode",
            "Amount (INR)",
            "Collected By",
        ])
        for row in ledger:
            writer.writerow([
                row["date"].strftime("%Y-%m-%d") if row["date"] else "",
                row["receipt_no"],
                row["fee_type"],
                row["student_short_id"],
                row["student_name"],
                row["mobile"],
                row["courses"],
                row["counsellor"],
                row["mode"],
                f"{row['amount']:.2f}",
                row["collected_by"],
            ])
        return response


class OverdueFeeReportView(RoleRequiredMixin, View):
    """
    Manager-only Overdue & Upcoming Fee Installments Report (Counsellor-tracked).
    Uses InstallmentSchedule (student, schedule_no, due_date, amount, remarks, status, is_overdue).
    Supports aging buckets (1-7, 8-30, 30+ days) and Excel-ready CSV export.
    """
    template_name = "students/report_overdue_fees.html"
    allowed_roles = [RoleChoices.MANAGER]

    def get(self, request):
        today = timezone.localdate()
        scope = request.GET.get("scope") or "overdue"  # overdue | upcoming | all_unpaid
        aging = request.GET.get("aging") or ""         # 1_7 | 8_30 | 30_plus
        counsellor_id = request.GET.get("counsellor") or ""
        q = (request.GET.get("q") or "").strip()

        schedules_qs = (
            InstallmentSchedule.objects.exclude(status__in=["PAID", "CANCELLED"])
            .filter(student__status="ACTIVE")
            .select_related("student", "student__counsellor")
            .prefetch_related("student__enrollments__course")
            .order_by("due_date", "schedule_no")
        )

        if counsellor_id:
            schedules_qs = schedules_qs.filter(student__counsellor_id=counsellor_id)
        if q:
            schedules_qs = schedules_qs.filter(
                Q(student__name__icontains=q) | Q(student__mobile_no__icontains=q)
            )

        if scope == "overdue":
            schedules_qs = schedules_qs.filter(due_date__lt=today)
        elif scope == "upcoming":
            schedules_qs = schedules_qs.filter(due_date__gte=today, due_date__lte=today + timedelta(days=7))

        rows = []
        bucket_counts = {"1_7": 0, "8_30": 0, "30_plus": 0}
        total_due_amount = Decimal("0.00")
        unique_students = set()

        for sch in schedules_qs:
            days_overdue = max((today - sch.due_date).days, 0) if sch.is_overdue else 0

            if sch.is_overdue:
                if days_overdue <= 7:
                    bucket_key, bucket_label, bucket_color = "1_7", "1–7 Days", "amber"
                elif days_overdue <= 30:
                    bucket_key, bucket_label, bucket_color = "8_30", "8–30 Days", "orange"
                else:
                    bucket_key, bucket_label, bucket_color = "30_plus", "30+ Days", "red"
                bucket_counts[bucket_key] += 1
            else:
                days_left = (sch.due_date - today).days
                bucket_key = "upcoming"
                bucket_label = "Due Today" if days_left == 0 else f"In {days_left}d"
                bucket_color = "green"

            if scope == "overdue" and aging and bucket_key != aging:
                continue

            student = sch.student
            row = {
                "schedule": sch,
                "student": student,
                "courses": _get_student_courses_label(student),
                "counsellor": _get_counsellor_label(student),
                "days_overdue": days_overdue,
                "bucket_key": bucket_key,
                "bucket_label": bucket_label,
                "bucket_color": bucket_color,
                "remaining_fee": student.remaining_fee,
            }
            rows.append(row)
            total_due_amount += sch.amount or Decimal("0.00")
            unique_students.add(student.pk)

        if request.GET.get("export") == "csv":
            return self._export_csv(rows, scope, today)

        # Catch-all: Active students with remaining_fee > 0 who have NO unpaid schedule
        scheduled_student_ids = set(
            InstallmentSchedule.objects.exclude(status__in=["PAID", "CANCELLED"]).values_list("student_id", flat=True)
        )
        unscheduled_qs = (
            Student.objects.filter(status="ACTIVE")
            .exclude(pk__in=scheduled_student_ids)
            .select_related("counsellor")
            .prefetch_related("enrollments__course")
        )
        if counsellor_id:
            unscheduled_qs = unscheduled_qs.filter(counsellor_id=counsellor_id)

        unscheduled_dues = [
            {
                "student": s,
                "counsellor": _get_counsellor_label(s),
                "courses": _get_student_courses_label(s),
                "remaining_fee": s.remaining_fee,
            }
            for s in unscheduled_qs
            if s.remaining_fee > 0
        ]

        return render(
            request,
            self.template_name,
            {
                "today": today,
                "scope": scope,
                "aging": aging,
                "selected_counsellor": counsellor_id,
                "q": q,
                "counsellors": User.objects.filter(
                    groups__name__in=[RoleChoices.COUNSELLOR, RoleChoices.MANAGER], is_active=True
                ).distinct().order_by("first_name", "username"),
                "rows": rows,
                "summary": {
                    "installment_count": len(rows),
                    "student_count": len(unique_students),
                    "total_due_amount": total_due_amount,
                    "buckets": bucket_counts,
                },
                "unscheduled_dues": unscheduled_dues,
            },
        )

    def _export_csv(self, rows, scope, today):
        filename = f"matrix_{scope}_fees_{today}.csv"
        response = HttpResponse(content_type="text/csv; charset=utf-8-sig")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Student ID",
            "Student Name",
            "Mobile",
            "Course(s)",
            "Counsellor",
            "Installment #",
            "Due Date",
            "Days Overdue",
            "Aging Bucket",
            "Installment Due (INR)",
            "Total Remaining Fee (INR)",
            "Schedule Status",
            "Remarks",
        ])
        for r in rows:
            sch = r["schedule"]
            writer.writerow([
                r["student"].short_id,
                r["student"].name,
                r["student"].mobile_no,
                r["courses"],
                r["counsellor"],
                sch.schedule_no,
                sch.due_date.strftime("%Y-%m-%d"),
                r["days_overdue"],
                r["bucket_label"],
                f"{sch.amount:.2f}",
                f"{r['remaining_fee']:.2f}",
                sch.get_status_display() if hasattr(sch, "get_status_display") else sch.status,
                sch.remarks,
            ])
        return response