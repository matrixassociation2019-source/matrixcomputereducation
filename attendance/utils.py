import calendar
from datetime import date
from django.utils import timezone
from .models import Attendance


def build_student_attendance_calendar(student, year: int = None, month: int = None, enrollment_id: int = None):
    today = timezone.localdate()
    year = year or today.year
    month = month or today.month

    enrollments = student.enrollments.select_related("course", "batch")
    records_qs = Attendance.objects.filter(
        student_course__student=student,
        date__year=year,
        date__month=month,
    ).select_related("student_course__course")

    if enrollment_id:
        records_qs = records_qs.filter(student_course_id=enrollment_id)

    # Map day -> list of attendance records for that day
    day_map = {}
    stats = {"PRESENT": 0, "ABSENT": 0, "LATE": 0, "LEAVE": 0, "HOLIDAY": 0, "TOTAL": 0}
    for rec in records_qs:
        day_map.setdefault(rec.date.day, []).append(rec)
        stats[rec.status] = stats.get(rec.status, 0) + 1
        stats["TOTAL"] += 1

    cal = calendar.Calendar(firstweekday=6)  # Sunday start
    weeks = []
    for week in cal.monthdayscalendar(year, month):
        week_cells = []
        for day_num in week:
            if day_num == 0:
                week_cells.append({"day": None, "records": []})
            else:
                week_cells.append({
                    "day": day_num,
                    "is_today": (year == today.year and month == today.month and day_num == today.day),
                    "records": day_map.get(day_num, []),
                })
        weeks.append(week_cells)

    attended = stats["PRESENT"] + stats["LATE"]
    working_days = stats["PRESENT"] + stats["ABSENT"] + stats["LATE"] + stats["LEAVE"]
    pct = round((attended / working_days) * 100, 1) if working_days else 0

    prev_month = (date(year, month, 1).replace(day=1) - __import__("datetime").timedelta(days=1))
    next_month = (date(year, month, 28) + __import__("datetime").timedelta(days=5)).replace(day=1)

    return {
        "cal_year": year,
        "cal_month": month,
        "cal_month_name": calendar.month_name[month],
        "cal_weeks": weeks,
        "cal_stats": stats,
        "cal_percentage": pct,
        "cal_prev": (prev_month.year, prev_month.month),
        "cal_next": (next_month.year, next_month.month),
        "cal_enrollments": enrollments,
        "selected_enrollment_id": enrollment_id,
    }