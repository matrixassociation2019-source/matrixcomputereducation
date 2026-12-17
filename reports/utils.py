import csv
from datetime import date, datetime, timedelta
from decimal import Decimal
from django.db import models
from django.http import HttpResponse
from accounts.models import RoleChoices
from django.apps import apps

def resolve_field(model, *candidates):
    """Safely resolves field names across minor schema variations."""
    existing = {f.name for f in model._meta.get_fields()}
    for name in candidates:
        if name in existing:
            return name
    return None


def parse_date(val, fallback):
    try:
        return datetime.strptime(val, "%Y-%m-%d").date() if val else fallback
    except (ValueError, TypeError):
        return fallback


def get_preset_range(preset, today):
    if preset == "today":
        return today, today
    if preset == "week":
        return today - timedelta(days=today.weekday()), today
    if preset == "year":
        return today.replace(month=1, day=1), today
    return today.replace(day=1), today


def get_last_n_month_starts(today: date, n: int = 6) -> list[date]:
    """Returns the 1st day of each of the last `n` months in chronological order."""
    months = []
    year, month = today.year, today.month
    for _ in range(n):
        months.append(date(year, month, 1))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    months.reverse()
    return months


def get_student_courses_label(student) -> str:
    codes = [sc.course.code for sc in student.enrollments.all() if sc.course_id]
    return ", ".join(codes) if codes else "—"


def get_counsellor_label(student) -> str:
    if student.counsellor:
        return student.counsellor.get_full_name() or student.counsellor.username
    return "Unassigned"


def get_installment_meta(InstallmentModel):
    """Returns resolved field names + datetime flag for Installment queries."""
    date_field = resolve_field(InstallmentModel, "payment_date", "paid_on", "date", "created_at")
    is_dt = bool(
        date_field and isinstance(InstallmentModel._meta.get_field(date_field), models.DateTimeField)
    )
    return {
        "date_field": date_field,
        "date_lookup": f"{date_field}__date" if is_dt else date_field,
        "mode_field": resolve_field(InstallmentModel, "payment_mode", "mode"),
        "receipt_field": resolve_field(InstallmentModel, "receipt_no", "receipt_number"),
        "collector_field": resolve_field(InstallmentModel, "received_by", "collected_by", "recorded_by", "created_by"),
        "amount_field": resolve_field(InstallmentModel, "amount", "amount_paid") or "amount",
    }


def build_csv_response(filename: str, headers: list[str], rows: list[list]) -> HttpResponse:
    """Returns an Excel-ready UTF-8 BOM CSV download (renders ₹ symbols cleanly)."""
    response = HttpResponse(content_type="text/csv; charset=utf-8-sig")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)
    writer.writerow(headers)
    writer.writerows(rows)
    return response


def get_reports_allowed_roles() -> list[str]:
    roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR, RoleChoices.TRAINER]
    if hasattr(RoleChoices, "TELECALLER"):
        roles.append(RoleChoices.TELECALLER)
    return roles


def get_attendance_rates(student_ids=None, start_date=None, end_date=None):
    """
    Schema-resilient attendance calculator.
    Returns (by_student_id, by_enrollment_id) where each value is:
    {"present": int, "total": int, "rate": float | None}.
    """
    att_model = None
    for app_label, model_name in (
        ("attendance", "StudentAttendance"),
        ("attendance", "Attendance"),
        ("attendance", "AttendanceRecord"),
        ("students", "StudentAttendance"),
    ):
        try:
            att_model = apps.get_model(app_label, model_name)
            break
        except LookupError:
            continue

    if att_model is None:
        return {}, {}

    date_field = resolve_field(att_model, "date", "attendance_date", "marked_date", "created_at")
    sc_field = resolve_field(att_model, "student_course", "enrollment")
    student_field = resolve_field(att_model, "student")
    status_field = resolve_field(att_model, "status")
    bool_field = resolve_field(att_model, "is_present", "present")

    qs = att_model.objects.all()
    if sc_field:
        qs = qs.select_related(sc_field)
    if student_ids:
        if student_field:
            qs = qs.filter(**{f"{student_field}_id__in": student_ids})
        elif sc_field:
            qs = qs.filter(**{f"{sc_field}__student_id__in": student_ids})

    if date_field:
        is_dt = isinstance(att_model._meta.get_field(date_field), models.DateTimeField)
        lookup = f"{date_field}__date" if is_dt else date_field
        if start_date:
            qs = qs.filter(**{f"{lookup}__gte": start_date})
        if end_date:
            qs = qs.filter(**{f"{lookup}__lte": end_date})

    present_tokens = {"PRESENT", "P", "LATE", "HALF_DAY"}
    ignore_tokens = {"HOLIDAY", "OFF", "CANCELLED"}

    by_student = {}
    by_enrollment = {}

    for rec in qs:
        if status_field:
            val = str(getattr(rec, status_field) or "").upper()
            if val in ignore_tokens:
                continue
            is_present = val in present_tokens
        elif bool_field:
            is_present = bool(getattr(rec, bool_field))
        else:
            continue

        sc_id = getattr(rec, f"{sc_field}_id", None) if sc_field else None
        st_id = getattr(rec, f"{student_field}_id", None) if student_field else None
        if st_id is None and sc_field:
            sc_obj = getattr(rec, sc_field, None)
            st_id = getattr(sc_obj, "student_id", None)

        if st_id is not None:
            entry = by_student.setdefault(st_id, {"present": 0, "total": 0})
            entry["total"] += 1
            if is_present:
                entry["present"] += 1

        if sc_id is not None:
            entry = by_enrollment.setdefault(sc_id, {"present": 0, "total": 0})
            entry["total"] += 1
            if is_present:
                entry["present"] += 1

    for bucket in (by_student, by_enrollment):
        for entry in bucket.values():
            entry["rate"] = round((entry["present"] / entry["total"]) * 100, 1) if entry["total"] else None

    return by_student, by_enrollment


def get_student_fee_totals(student):
    """Safely computes (total_fee, paid_fee, remaining_fee) across Student schemas."""
    remaining = getattr(student, "remaining_fee", None) or Decimal("0.00")
    total = None
    for attr in ("total_fee", "final_fee", "net_fee", "course_fee", "payable_fee"):
        val = getattr(student, attr, None)
        if val is not None:
            total = Decimal(str(val))
            break
    paid = None
    for attr in ("paid_fee", "total_paid", "amount_paid", "fee_paid"):
        val = getattr(student, attr, None)
        if val is not None:
            paid = Decimal(str(val))
            break

    if total is None and paid is not None:
        total = paid + remaining
    elif paid is None and total is not None:
        paid = max(total - remaining, Decimal("0.00"))
    elif total is None and paid is None:
        total = remaining
        paid = Decimal("0.00")
    return total, paid, remaining