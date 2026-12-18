from datetime import datetime
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import JsonResponse
from django.db import transaction
from django.shortcuts import redirect, render, get_object_or_404
from django.utils import timezone
from django.views import View
from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices
from centers.models import Batch, Center
from students.models import StudentCourse, Student
from .forms import StudentHolidayForm, ManagerStaffTimeLogForm, StaffShiftForm
from .models import Attendance, StudentHoliday, StaffShift, StaffTimeLog
from django.db.models import Q
from accounts.models import User

# from whatsapp.services import send_staff_late_auto_alert


class RollCallView(RoleRequiredMixin, View):
    """
    Fast 1-minute attendance screen.
    - Trainers can edit any date.
    - Trainers can switch to any batch/center to cover for absent colleagues.
    """
    template_name = "attendance/roll_call.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.TRAINER]

    def _parse_date(self, date_str):
        try:
            return datetime.strptime(date_str, "%Y-%m-%d").date() if date_str else timezone.localdate()
        except ValueError:
            return timezone.localdate()

    def get(self, request):
        selected_date = self._parse_date(request.GET.get("date"))
        center_id = request.GET.get("center") or ""
        batch_id = request.GET.get("batch") or ""
        scope = request.GET.get("scope", "my" if request.user.is_trainer and not request.user.is_manager else "all")

        enrollments = StudentCourse.objects.filter(
            status=StudentCourse.Status.ACTIVE,
            student__status="ACTIVE",
        ).select_related("student", "course", "center", "batch", "trainer")

        if scope == "my" and request.user.is_trainer:
            enrollments = enrollments.filter(trainer=request.user)
        if center_id:
            enrollments = enrollments.filter(center_id=center_id)
        if batch_id:
            enrollments = enrollments.filter(batch_id=batch_id)

        enrollments = enrollments.order_by("batch__start_time", "student__name")

        existing_map = {
            a.student_course_id: a
            for a in Attendance.objects.filter(student_course__in=enrollments, date=selected_date)
        }

        rows = []
        for sc in enrollments:
            rec = existing_map.get(sc.pk)
            rows.append({
                "sc": sc,
                "status": rec.status if rec else "",
                "remarks": rec.remarks if rec else "",
            })

        return render(
            request,
            self.template_name,
            {
                "selected_date": selected_date,
                "centers": Center.objects.filter(is_active=True),
                "batches": Batch.objects.filter(is_active=True),
                "selected_center": center_id,
                "selected_batch": batch_id,
                "scope": scope,
                "rows": rows,
                "status_choices": Attendance.Status.choices,
            },
        )

    @transaction.atomic
    def post(self, request):
        selected_date = self._parse_date(request.POST.get("date"))
        sc_ids = request.POST.getlist("sc_ids")
        saved_count = 0

        for sc_id in sc_ids:
            status = request.POST.get(f"status_{sc_id}")
            remarks = request.POST.get(f"remarks_{sc_id}", "").strip()
            if status in Attendance.Status.values:
                Attendance.objects.update_or_create(
                    student_course_id=sc_id,
                    date=selected_date,
                    defaults={
                        "status": status,
                        "remarks": remarks,
                        "marked_by": request.user,
                    },
                )
                saved_count += 1

        messages.success(request, f"Saved attendance for {saved_count} student(s) on {selected_date.strftime('%d %b %Y')}.")
        return redirect(request.get_full_path())


class StudentHolidayCreateView(RoleRequiredMixin, View):
    """Marks a multi-day holiday/vacation for a student."""
    template_name = "attendance/holiday_form.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.TRAINER, RoleChoices.COUNSELLOR]

    def get(self, request):
        form = StudentHolidayForm()
        recent_holidays = StudentHoliday.objects.select_related("student", "created_by")[:20]
        return render(request, self.template_name, {"form": form, "recent_holidays": recent_holidays})

    @transaction.atomic
    def post(self, request):
        form = StudentHolidayForm(request.POST)
        if form.is_valid():
            holiday = form.save(commit=False)
            holiday.created_by = request.user
            holiday.save()
            holiday.apply_to_attendance()
            messages.success(
                request,
                f"Holiday marked for {holiday.student.name} ({holiday.start_date} to {holiday.end_date}).",
            )
            return redirect("attendance:holiday_create")

        recent_holidays = StudentHoliday.objects.select_related("student", "created_by")[:20]
        return render(request, self.template_name, {"form": form, "recent_holidays": recent_holidays})

class UnmarkedAttendanceReportView(RoleRequiredMixin, View):
    """
    Manager-only page showing all active students whose attendance has NOT been marked today,
    with filters by Trainer, Batch, and Student name/ID.
    """
    template_name = "attendance/unmarked_report.html"
    allowed_roles = [RoleChoices.MANAGER]

    def get(self, request):
        today = timezone.localdate()
        trainer_id = request.GET.get("trainer") or ""
        batch_id = request.GET.get("batch") or ""
        student_q = (request.GET.get("student") or "").strip()

        marked_sc_ids = Attendance.objects.filter(date=today).values_list("student_course_id", flat=True)

        unmarked_qs = (
            StudentCourse.objects.filter(
                status=StudentCourse.Status.ACTIVE,
                student__status="ACTIVE",
            )
            .exclude(pk__in=marked_sc_ids)
            .select_related("student", "course", "center", "batch", "trainer")
            .order_by("trainer__username", "batch__start_time", "student__name")
        )

        if trainer_id == "unassigned":
            unmarked_qs = unmarked_qs.filter(trainer__isnull=True)
        elif trainer_id:
            unmarked_qs = unmarked_qs.filter(trainer_id=trainer_id)

        if batch_id:
            unmarked_qs = unmarked_qs.filter(batch_id=batch_id)

        if student_q:
            unmarked_qs = unmarked_qs.filter(
                Q(student__name__icontains=student_q)
                | Q(student__mobile_no__icontains=student_q)
            )

        trainers = User.objects.filter(groups__name=RoleChoices.TRAINER, is_active=True).distinct().order_by("username")
        batches = Batch.objects.filter(is_active=True).order_by("start_time")

        return render(
            request,
            self.template_name,
            {
                "today": today,
                "unmarked_list": unmarked_qs,
                "trainers": trainers,
                "batches": batches,
                "selected_trainer": trainer_id,
                "selected_batch": batch_id,
                "student_q": student_q,
            },
        )


def format_minutes(total_mins: int) -> str:
    if total_mins <= 0:
        return "0h 0m"
    hrs, rem = divmod(total_mins, 60)
    return f"{hrs}h {rem}m"


class StaffSelfPunchView(LoginRequiredMixin, View):
    """
    1-Click Check In / Check Out for any logged-in staff member.
    - Supports multiple sessions per day (split shifts).
    - Validates the submitted center and falls back to employee_profile.primary_center.
    - Preserves Check-In late_minutes when Checking Out.
    """
    def post(self, request):
        today = timezone.localdate()
        now_time = timezone.localtime().time().replace(second=0, microsecond=0)

        open_session = (
            StaffTimeLog.objects.filter(staff=request.user, date=today, out_time__isnull=True)
            .order_by("-in_time")
            .first()
        )
        # if log.late_minutes > 0:
        #     send_staff_late_auto_alert(log)

        if open_session:
            open_session.out_time = now_time
            open_session.save(update_fields=["out_time"])
            total_mins = sum(
                log.duration_minutes for log in StaffTimeLog.objects.filter(staff=request.user, date=today)
            )
            messages.success(
                request,
                f"Checked Out at {now_time.strftime('%I:%M %p')}. "
                f"Session: {open_session.duration_display} | Total Today: {format_minutes(total_mins)}.",
            )
        else:
            raw_center = (request.POST.get("center") or "").strip()
            center_id = None
            if raw_center.isdigit():
                center_id = (
                    Center.objects.filter(pk=int(raw_center), is_active=True)
                    .values_list("pk", flat=True)
                    .first()
                )

            # Server-side fallback to employee's primary center if no center was submitted
            if center_id is None:
                emp = getattr(request.user, "employee_profile", None)
                if emp and emp.primary_center_id:
                    center_id = (
                        Center.objects.filter(pk=emp.primary_center_id, is_active=True)
                        .values_list("pk", flat=True)
                        .first()
                    )

            log = StaffTimeLog.objects.create(
                staff=request.user,
                date=today,
                in_time=now_time,
                center_id=center_id,
                status=StaffTimeLog.Status.PRESENT,
                marked_by=request.user,
            )
            late_note = (
                f" ({log.late_display} late after {StaffTimeLog.LATE_GRACE_MINUTES}m grace)"
                if log.late_minutes > 0
                else ""
            )
            messages.success(request, f"Checked In at {now_time.strftime('%I:%M %p')}{late_note}.")

        return redirect(request.POST.get("next") or "dashboard")


class StaffAttendanceRegisterView(RoleRequiredMixin, View):
    """
    Manager view for:
      1. Daily Staff In/Out Register (with split-shift total hours & late calculation)
      2. Manual Manager entry/correction
      3. Monthly Faculty Hours & Days Summary
    """
    template_name = "attendance/staff_attendance.html"
    allowed_roles = [RoleChoices.MANAGER]

    def _parse_date(self, val, fallback):
        try:
            return datetime.strptime(val, "%Y-%m-%d").date() if val else fallback
        except ValueError:
            return fallback

    def _parse_month(self, val, fallback):
        try:
            return datetime.strptime(val, "%Y-%m").date() if val else fallback
        except ValueError:
            return fallback

    def get(self, request):
        today = timezone.localdate()
        selected_date = self._parse_date(request.GET.get("date"), today)
        selected_month = self._parse_month(request.GET.get("month"), today.replace(day=1))

        all_staff = User.objects.filter(is_active=True).order_by("first_name", "username")

        # 1. Daily Logs grouped by staff
        daily_logs = StaffTimeLog.objects.filter(date=selected_date).select_related("staff", "center")
        logs_by_staff = {}
        for log in daily_logs:
            logs_by_staff.setdefault(log.staff_id, []).append(log)

        daily_rows = []
        for member in all_staff:
            sessions = logs_by_staff.get(member.pk, [])
            total_mins = sum(s.duration_minutes for s in sessions)
            total_late = sum(s.late_minutes for s in sessions)
            is_currently_in = any(s.in_time and not s.out_time for s in sessions)

            if not sessions:
                day_status = "Not Marked"
            elif any(s.status == StaffTimeLog.Status.LEAVE for s in sessions):
                day_status = "On Leave"
            elif any(s.status == StaffTimeLog.Status.ABSENT for s in sessions):
                day_status = "Absent"
            elif any(s.status == StaffTimeLog.Status.HALF_DAY for s in sessions):
                day_status = "Half Day"
            else:
                day_status = "Present"

            daily_rows.append({
                "staff": member,
                "sessions": sessions,
                "total_display": format_minutes(total_mins),
                "total_late": total_late,
                "is_currently_in": is_currently_in,
                "day_status": day_status,
            })

        # 2. Monthly Summary per staff
        month_logs = StaffTimeLog.objects.filter(
            date__year=selected_month.year,
            date__month=selected_month.month,
        )
        month_map = {}
        for log in month_logs:
            bucket = month_map.setdefault(log.staff_id, {"dates": set(), "mins": 0, "late": 0, "sessions": 0})
            if log.status in (StaffTimeLog.Status.PRESENT, StaffTimeLog.Status.HALF_DAY):
                bucket["dates"].add(log.date)
            bucket["mins"] += log.duration_minutes
            bucket["late"] += log.late_minutes
            bucket["sessions"] += 1

        monthly_rows = []
        for member in all_staff:
            b = month_map.get(member.pk, {"dates": set(), "mins": 0, "late": 0, "sessions": 0})
            monthly_rows.append({
                "staff": member,
                "days_present": len(b["dates"]),
                "sessions": b["sessions"],
                "total_hours": format_minutes(b["mins"]),
                "total_late": b["late"],
            })

        manual_form = ManagerStaffTimeLogForm(initial={"date": selected_date})

        return render(
            request,
            self.template_name,
            {
                "selected_date": selected_date,
                "selected_month": selected_month,
                "daily_rows": daily_rows,
                "monthly_rows": monthly_rows,
                "manual_form": manual_form,
            },
        )

    def post(self, request):
        form = ManagerStaffTimeLogForm(request.POST)
        if form.is_valid():
            log = form.save(commit=False)
            log.marked_by = request.user
            log.save()
            messages.success(request, f"Recorded staff time log for {log.staff.username} on {log.date}.")
        else:
            messages.error(request, "Invalid time log entry. Please check the fields.")
        return redirect("attendance:staff_register")


class StaffShiftManageView(RoleRequiredMixin, View):
    """Manager page to configure Full-Day, Half-Day, or Split Shifts for staff/trainers."""
    template_name = "attendance/staff_shifts.html"
    allowed_roles = [RoleChoices.MANAGER]

    def get(self, request):
        form = StaffShiftForm()
        shifts = StaffShift.objects.select_related("staff", "center").order_by("staff__username", "start_time")
        return render(request, self.template_name, {"form": form, "shifts": shifts})

    def post(self, request):
        form = StaffShiftForm(request.POST)
        if form.is_valid():
            shift = form.save()
            messages.success(request, f"Added shift '{shift.shift_label}' for {shift.staff.username}.")
            return redirect("attendance:staff_shifts")
        shifts = StaffShift.objects.select_related("staff", "center").order_by("staff__username", "start_time")
        return render(request, self.template_name, {"form": form, "shifts": shifts})


class StaffShiftDeleteView(RoleRequiredMixin, View):
    allowed_roles = [RoleChoices.MANAGER]

    def post(self, request, pk):
        shift = get_object_or_404(StaffShift, pk=pk)
        shift.delete()
        messages.success(request, "Shift removed.")
        return redirect("attendance:staff_shifts")



class QuickMarkAttendanceView(RoleRequiredMixin, View):
    """
    Calendar click-to-mark endpoint for a single student & date:
    - GET  /attendance/quick-mark/?student_id=<id>&date=YYYY-MM-DD
    - POST /attendance/quick-mark/  (action='save' | 'clear')
    """
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.TRAINER]

    def _can_access_student(self, user, student: Student) -> bool:
        if user.is_manager or user.is_batch_manager:
            return True
        return student.enrollments.filter(trainer=user).exists()

    def _parse_date(self, raw_date: str):
        try:
            return datetime.strptime((raw_date or "").strip(), "%Y-%m-%d").date()
        except ValueError:
            return None

    def get(self, request):
        student_id = (request.GET.get("student_id") or "").strip()
        att_date = self._parse_date(request.GET.get("date"))

        if not student_id.isdigit() or not att_date:
            return JsonResponse({"ok": False, "error": "Invalid student or date."}, status=400)

        student = get_object_or_404(Student, pk=int(student_id))
        if not self._can_access_student(request.user, student):
            return JsonResponse({"ok": False, "error": "You do not have permission to mark this student."}, status=403)

        enrollments = list(
            student.enrollments.select_related("course", "batch", "center")
            .order_by("status", "course__name")
        )
        existing_map = {
            a.student_course_id: a
            for a in Attendance.objects.filter(
                student_course__student=student,
                date=att_date,
            ).select_related("marked_by")
        }

        courses_data = []
        for sc in enrollments:
            att = existing_map.get(sc.pk)
            batch_part = f" • {sc.batch.name}" if sc.batch else ""
            courses_data.append({
                "sc_id": sc.pk,
                "label": f"{sc.course.code} — {sc.course.name}{batch_part}",
                "course_status": sc.get_status_display(),
                "attendance_status": att.status if att else "",
                "remarks": att.remarks if att else "",
                "marked_by": (
                    (att.marked_by.get_full_name() or att.marked_by.username)
                    if (att and att.marked_by)
                    else ""
                ),
            })

        return JsonResponse({
            "ok": True,
            "date": att_date.strftime("%Y-%m-%d"),
            "date_display": att_date.strftime("%a, %d %b %Y"),
            "is_sunday": att_date.weekday() == 6,
            "is_future": att_date > timezone.localdate(),
            "courses": courses_data,
        })

    def post(self, request):
        sc_id = (request.POST.get("student_course_id") or "").strip()
        att_date = self._parse_date(request.POST.get("date"))
        action = (request.POST.get("action") or "save").strip()

        if not sc_id.isdigit() or not att_date:
            return JsonResponse({"ok": False, "error": "Missing course or valid date."}, status=400)

        sc = get_object_or_404(StudentCourse.objects.select_related("student", "course"), pk=int(sc_id))
        if not self._can_access_student(request.user, sc.student):
            return JsonResponse({"ok": False, "error": "Permission denied for this student."}, status=403)

        if action == "clear":
            deleted, _ = Attendance.objects.filter(student_course=sc, date=att_date).delete()
            if deleted:
                messages.info(
                    request,
                    f"Cleared attendance for {sc.student.name} ({sc.course.code}) on {att_date.strftime('%d %b %Y')}.",
                )
            return JsonResponse({"ok": True, "action": "cleared"})

        status = (request.POST.get("status") or "").strip()
        remarks = (request.POST.get("remarks") or "").strip()

        valid_statuses = {choice[0] for choice in Attendance.Status.choices}
        if status not in valid_statuses:
            return JsonResponse({"ok": False, "error": "Please select an attendance status."}, status=400)

        # Guard: future dates can only be marked as planned Leave or Holiday
        if att_date > timezone.localdate() and status not in (
            Attendance.Status.LEAVE,
            Attendance.Status.HOLIDAY,
        ):
            return JsonResponse(
                {
                    "ok": False,
                    "error": "Future dates can only be marked as Leave or Holiday.",
                },
                status=400,
            )

        att, created = Attendance.objects.update_or_create(
            student_course=sc,
            date=att_date,
            defaults={
                "status": status,
                "remarks": remarks,
                "marked_by": request.user,
            },
        )

        verb = "Marked" if created else "Updated"
        messages.success(
            request,
            f"{verb} {sc.student.name} ({sc.course.code}) as {att.get_status_display()} for {att_date.strftime('%d %b %Y')}.",
        )
        return JsonResponse({"ok": True, "action": "saved", "status": att.status})