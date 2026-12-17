import csv
from datetime import date, datetime, timedelta
from decimal import Decimal
from django.db import models
from django.http import HttpResponse
from accounts.models import RoleChoices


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