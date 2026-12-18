from collections import OrderedDict
from datetime import datetime, timedelta
from decimal import Decimal

from django.db.models import Q, Sum
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices, User
from exams.models import StudentExam
from students.models import Installment, InstallmentSchedule, Student
from whatsapp.models import WhatsAppLog

from ..utils import (
    build_csv_response,
    get_counsellor_label,
    get_installment_meta,
    get_preset_range,
    get_student_courses_label,
    parse_date,
)


class FinancialSummaryView(RoleRequiredMixin, View):
    """
    Financial Summary & Daily Reconciliation Dashboard (Center-Agnostic).
    - Manager: Full institute access + Counsellor filter.
    - Counsellor: Strictly own students & collections only.
    - Supports interactive Chart.js visuals + filter-aware Excel-ready CSV export.
    """
    template_name = "reports/finance.html"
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

        payment_mode = request.GET.get("mode") or ""
        raw_counsellor = (request.GET.get("counsellor") or "").strip()
        if is_manager:
            counsellor_id = raw_counsellor if raw_counsellor.isdigit() else ""
        else:
            counsellor_id = str(user.pk)

        meta = get_installment_meta(Installment)
        date_field = meta["date_field"]
        date_lookup = meta["date_lookup"]
        mode_field = meta["mode_field"]
        receipt_field = meta["receipt_field"]
        collector_field = meta["collector_field"]
        amount_field = meta["amount_field"]

        # 1. Main Course Fee Installments
        inst_qs = Installment.objects.select_related("student", "student__counsellor").prefetch_related(
            "student__enrollments__course"
        )
        if collector_field:
            inst_qs = inst_qs.select_related(collector_field)
        if date_lookup:
            inst_qs = inst_qs.filter(**{f"{date_lookup}__gte": start_date, f"{date_lookup}__lte": end_date})
        if payment_mode and mode_field:
            inst_qs = inst_qs.filter(**{mode_field: payment_mode})
        if counsellor_id:
            inst_qs = inst_qs.filter(student__counsellor_id=int(counsellor_id))

        # 2. Separate ₹250 Exam Fees Collected by Trainers
        exam_qs = (
            StudentExam.objects.filter(
                exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER,
                fee_collected_date__gte=start_date,
                fee_collected_date__lte=end_date,
            )
            .exclude(status=StudentExam.Status.CANCELLED)
            .select_related(
                "student_course__student",
                "student_course__student__counsellor",
                "student_course__course",
                "exam_type",
                "fee_collected_by",
            )
        )
        if payment_mode:
            exam_qs = exam_qs.filter(exam_fee_mode=payment_mode)
        if counsellor_id:
            exam_qs = exam_qs.filter(student_course__student__counsellor_id=int(counsellor_id))

        # 3. Unified Ledger + Breakdowns + Chart Series
        ledger = []
        mode_map = {}
        counsellor_map = {}
        daily_trend = OrderedDict()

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

        def _add_trend(rec_date, amount, is_exam=False):
            key = rec_date.strftime("%Y-%m-%d")
            pt = daily_trend.setdefault(key, {"label": rec_date.strftime("%d %b"), "main": 0.0, "exam": 0.0})
            if is_exam:
                pt["exam"] += float(amount)
            else:
                pt["main"] += float(amount)

        for inst in inst_qs:
            amt = getattr(inst, amount_field) or Decimal("0.00")
            raw_date = getattr(inst, date_field) if date_field else today
            rec_date = raw_date.date() if isinstance(raw_date, datetime) else (raw_date or today)
            mode_val = getattr(inst, mode_field, "") if mode_field else ""
            mode_display = (
                getattr(inst, f"get_{mode_field}_display")()
                if mode_field and hasattr(inst, f"get_{mode_field}_display")
                else (mode_val or "Unspecified")
            )
            receipt_no = getattr(inst, receipt_field, "") if receipt_field else f"INST-{inst.pk}"
            collector = getattr(inst, collector_field, None) if collector_field else None
            counsellor_name = get_counsellor_label(inst.student)

            main_total += amt
            _add_tally(mode_map, mode_display, amt, is_exam=False)
            _add_tally(counsellor_map, counsellor_name, amt, is_exam=False)
            _add_trend(rec_date, amt, is_exam=False)

            ledger.append({
                "date": rec_date,
                "receipt_no": receipt_no or f"INST-{inst.pk}",
                "fee_type": "Main Course Fee",
                "student_id": inst.student.pk,
                "student_short_id": inst.student.short_id,
                "student_name": inst.student.name,
                "mobile": inst.student.mobile_no,
                "courses": get_student_courses_label(inst.student),
                "counsellor": counsellor_name,
                "mode": mode_display,
                "amount": amt,
                "collected_by": (collector.get_full_name() or collector.username) if collector else "—",
            })

        for ex in exam_qs:
            amt = ex.exam_fee or Decimal("0.00")
            student = ex.student_course.student
            rec_date = ex.fee_collected_date or today
            mode_display = ex.get_exam_fee_mode_display() if ex.exam_fee_mode else "Unspecified"
            counsellor_name = get_counsellor_label(student)
            collector = ex.fee_collected_by
            exam_code = ex.exam_type.code if ex.exam_type else ex.student_course.course.code

            exam_total += amt
            _add_tally(mode_map, mode_display, amt, is_exam=True)
            _add_tally(counsellor_map, counsellor_name, amt, is_exam=True)
            _add_trend(rec_date, amt, is_exam=True)

            ledger.append({
                "date": rec_date,
                "receipt_no": ex.fee_receipt_no or f"EXM-{ex.pk}",
                "fee_type": f"Exam Fee ({exam_code})",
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

        # 4. Filter-Aware CSV Export
        if request.GET.get("export") == "csv":
            csv_rows = [
                [
                    r["date"].strftime("%Y-%m-%d") if r["date"] else "",
                    r["receipt_no"],
                    r["fee_type"],
                    r["student_short_id"],
                    r["student_name"],
                    r["mobile"],
                    r["courses"],
                    r["counsellor"],
                    r["mode"],
                    f"{r['amount']:.2f}",
                    r["collected_by"],
                ]
                for r in ledger
            ]
            return build_csv_response(
                filename=f"matrix_finance_ledger_{start_date}_to_{end_date}.csv",
                headers=[
                    "Date", "Receipt No", "Fee Type", "Student ID", "Student Name",
                    "Mobile", "Course(s)", "Counsellor", "Payment Mode", "Amount (INR)", "Collected By",
                ],
                rows=csv_rows,
            )

        # 5. Overall Pending Receivables (Scoped & Prefetched)
        active_students = Student.objects.filter(status="ACTIVE").prefetch_related("installments")
        if counsellor_id:
            active_students = active_students.filter(counsellor_id=int(counsellor_id))
        pending_main_due = sum((s.remaining_fee for s in active_students if s.remaining_fee > 0), Decimal("0.00"))

        pending_exam_qs = StudentExam.objects.filter(
            exam_fee_status=StudentExam.FeeStatus.PENDING
        ).exclude(status=StudentExam.Status.CANCELLED)
        if counsellor_id:
            pending_exam_qs = pending_exam_qs.filter(student_course__student__counsellor_id=int(counsellor_id))
        pending_exam_due = pending_exam_qs.aggregate(total=Sum("exam_fee"))["total"] or Decimal("0.00")

        sorted_modes = sorted(mode_map.values(), key=lambda x: x["total"], reverse=True)
        sorted_trend = [daily_trend[k] for k in sorted(daily_trend.keys())]

        finance_charts = {
            "trend": {
                "labels": [p["label"] for p in sorted_trend],
                "main": [round(p["main"], 2) for p in sorted_trend],
                "exam": [round(p["exam"], 2) for p in sorted_trend],
            },
            "modes": {
                "labels": [m["label"] for m in sorted_modes],
                "values": [float(m["total"]) for m in sorted_modes],
            },
        }

        return render(
            request,
            self.template_name,
            {
                "is_manager": is_manager,
                "preset": preset,
                "start_date": start_date,
                "end_date": end_date,
                "selected_mode": payment_mode,
                "selected_counsellor": counsellor_id if is_manager else "",
                "counsellors": (
                    User.objects.filter(
                        groups__name__in=[RoleChoices.COUNSELLOR, RoleChoices.MANAGER], is_active=True
                    )
                    .distinct()
                    .order_by("first_name", "username")
                    if is_manager
                    else []
                ),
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
                "mode_breakdown": sorted_modes,
                "counsellor_breakdown": sorted(counsellor_map.values(), key=lambda x: x["total"], reverse=True),
                "ledger": ledger,
                "finance_charts": finance_charts,
            },
        )


class OverdueFeeReportView(RoleRequiredMixin, View):
    """
    Overdue & Upcoming Fee Installments Report with WhatsApp Reminder tracking.
    - Manager: Full institute records + Counsellor filter.
    - Counsellor: Strictly own assigned students only.
    """
    template_name = "reports/overdue_fees.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR]

    def get(self, request):
        user = request.user
        is_manager = user.is_manager
        today = timezone.localdate()

        scope = request.GET.get("scope") or "overdue"  # overdue | upcoming | all_unpaid
        aging = request.GET.get("aging") or ""         # 1_7 | 8_30 | 30_plus
        raw_counsellor = (request.GET.get("counsellor") or "").strip()
        if is_manager:
            counsellor_id = raw_counsellor if raw_counsellor.isdigit() else ""
        else:
            counsellor_id = str(user.pk)
        q = (request.GET.get("q") or "").strip()

        schedules_qs = (
            InstallmentSchedule.objects.exclude(status__in=["PAID", "CANCELLED"])
            .filter(student__status="ACTIVE")
            .select_related("student", "student__counsellor")
            .prefetch_related("student__enrollments__course", "student__installments")
            .order_by("due_date", "schedule_no")
        )

        if counsellor_id:
            schedules_qs = schedules_qs.filter(student__counsellor_id=int(counsellor_id))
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
            days_overdue = max((today - sch.due_date).days, 0) if (sch.due_date and sch.is_overdue) else 0

            if sch.is_overdue:
                if days_overdue <= 7:
                    bucket_key, bucket_label, bucket_color = "1_7", "1–7 Days", "amber"
                elif days_overdue <= 30:
                    bucket_key, bucket_label, bucket_color = "8_30", "8–30 Days", "orange"
                else:
                    bucket_key, bucket_label, bucket_color = "30_plus", "30+ Days", "red"
                bucket_counts[bucket_key] += 1
            else:
                days_left = (sch.due_date - today).days if sch.due_date else 0
                bucket_key = "upcoming"
                bucket_label = "Due Today" if days_left == 0 else f"In {days_left}d"
                bucket_color = "green"

            if scope == "overdue" and aging and bucket_key != aging:
                continue

            student = sch.student
            rows.append({
                "schedule": sch,
                "student": student,
                "courses": get_student_courses_label(student),
                "counsellor": get_counsellor_label(student),
                "days_overdue": days_overdue,
                "bucket_key": bucket_key,
                "bucket_label": bucket_label,
                "bucket_color": bucket_color,
                "remaining_fee": student.remaining_fee,
                "last_wa_sent_at": None,
                "last_wa_sent_by": "",
            })
            total_due_amount += sch.amount or Decimal("0.00")
            unique_students.add(student.pk)

        if request.GET.get("export") == "csv":
            csv_rows = [
                [
                    r["student"].short_id,
                    r["student"].name,
                    r["student"].mobile_no,
                    r["courses"],
                    r["counsellor"],
                    r["schedule"].schedule_no,
                    r["schedule"].due_date.strftime("%Y-%m-%d") if r["schedule"].due_date else "",
                    r["days_overdue"],
                    r["bucket_label"],
                    f"{r['schedule'].amount:.2f}",
                    f"{r['remaining_fee']:.2f}",
                    (
                        r["schedule"].get_status_display()
                        if hasattr(r["schedule"], "get_status_display")
                        else r["schedule"].status
                    ),
                    r["schedule"].remarks,
                ]
                for r in rows
            ]
            return build_csv_response(
                filename=f"matrix_{scope}_fees_{today}.csv",
                headers=[
                    "Student ID", "Student Name", "Mobile", "Course(s)", "Counsellor",
                    "Installment #", "Due Date", "Days Overdue", "Aging Bucket",
                    "Installment Due (INR)", "Total Remaining Fee (INR)", "Schedule Status", "Remarks",
                ],
                rows=csv_rows,
            )

        # Catch-all: Active students with remaining_fee > 0 but no unpaid schedule
        scheduled_ids = set(
            InstallmentSchedule.objects.exclude(status__in=["PAID", "CANCELLED"]).values_list("student_id", flat=True)
        )
        unscheduled_qs = (
            Student.objects.filter(status="ACTIVE")
            .exclude(pk__in=scheduled_ids)
            .select_related("counsellor")
            .prefetch_related("enrollments__course", "installments")
        )
        if counsellor_id:
            unscheduled_qs = unscheduled_qs.filter(counsellor_id=int(counsellor_id))
        if q:
            unscheduled_qs = unscheduled_qs.filter(Q(name__icontains=q) | Q(mobile_no__icontains=q))

        unscheduled_dues = [
            {
                "student": s,
                "counsellor": get_counsellor_label(s),
                "courses": get_student_courses_label(s),
                "remaining_fee": s.remaining_fee,
                "last_wa_sent_at": None,
                "last_wa_sent_by": "",
            }
            for s in unscheduled_qs
            if s.remaining_fee > 0
        ]

        # Single-query WhatsApp anti-spam lookup for both scheduled & unscheduled dues
        ref_keys = [f"schedule:{r['schedule'].pk}" for r in rows] + [
            f"student:{u['student'].pk}" for u in unscheduled_dues
        ]
        if ref_keys:
            wa_last_map = {}
            wa_logs = (
                WhatsAppLog.objects.filter(reference_key__in=ref_keys)
                .select_related("sent_by")
                .order_by("-sent_at")
            )
            for log in wa_logs:
                if log.reference_key not in wa_last_map:
                    sender = (
                        (log.sent_by.get_full_name() or log.sent_by.username)
                        if log.sent_by
                        else "Auto"
                    )
                    wa_last_map[log.reference_key] = (log.sent_at, sender)

            for r in rows:
                hit = wa_last_map.get(f"schedule:{r['schedule'].pk}")
                if hit:
                    r["last_wa_sent_at"], r["last_wa_sent_by"] = hit

            for u in unscheduled_dues:
                hit = wa_last_map.get(f"student:{u['student'].pk}")
                if hit:
                    u["last_wa_sent_at"], u["last_wa_sent_by"] = hit

        return render(
            request,
            self.template_name,
            {
                "is_manager": is_manager,
                "today": today,
                "scope": scope,
                "aging": aging,
                "selected_counsellor": counsellor_id if is_manager else "",
                "q": q,
                "counsellors": (
                    User.objects.filter(
                        groups__name__in=[RoleChoices.COUNSELLOR, RoleChoices.MANAGER], is_active=True
                    )
                    .distinct()
                    .order_by("first_name", "username")
                    if is_manager
                    else []
                ),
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