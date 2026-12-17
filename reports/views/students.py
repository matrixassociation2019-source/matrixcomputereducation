from decimal import Decimal
from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices, User
from certificates.models import Certificate
from courses.models import Course
from exams.models import StudentExam
from students.models import InstallmentSchedule, Student

from ..utils import (
    build_csv_response,
    get_attendance_rates,
    get_counsellor_label,
    get_student_fee_totals,
)


class StudentMasterReportView(RoleRequiredMixin, View):
    """
    Comprehensive Student Master Report:
    - Manager: Full institute students + all filters.
    - Counsellor: Strictly own assigned students.
    - Trainer: Strictly students enrolled under that trainer.
    Covers: Course status, Overdue deadlines, Attendance %, Fee balance, Exams & Pending Certificates.
    """
    template_name = "reports/students.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR, RoleChoices.TRAINER]

    def get(self, request):
        user = request.user
        today = timezone.localdate()
        is_manager = user.is_manager

        student_status = request.GET.get("status") or ""
        course_id = request.GET.get("course") or ""
        counsellor_id = (request.GET.get("counsellor") or "") if is_manager else ""
        trainer_id = (request.GET.get("trainer") or "") if is_manager else ""
        flag = request.GET.get("flag") or ""  # overdue_course | fee_due | low_attendance | cert_pending
        q = (request.GET.get("q") or "").strip()

        students_qs = Student.objects.select_related("counsellor").prefetch_related(
            "enrollments__course",
            "enrollments__trainer",
            "enrollments__center",
            "enrollments__batch",
            "enrollments__exams__certificate",
        ).order_by("name")

        # Strict Role Scoping
        if not is_manager:
            role_q = Q()
            if user.is_counsellor:
                role_q |= Q(counsellor=user)
            if user.is_trainer:
                role_q |= Q(enrollments__trainer=user)
            students_qs = students_qs.filter(role_q).distinct()

        if student_status:
            students_qs = students_qs.filter(status=student_status)
        if course_id:
            students_qs = students_qs.filter(enrollments__course_id=course_id).distinct()
        if counsellor_id:
            students_qs = students_qs.filter(counsellor_id=counsellor_id)
        if trainer_id:
            students_qs = students_qs.filter(enrollments__trainer_id=trainer_id).distinct()
        if q:
            students_qs = students_qs.filter(
                Q(name__icontains=q) | Q(mobile_no__icontains=q)
            )

        students_list = list(students_qs)
        student_ids = [s.pk for s in students_list]

        # Batch-load attendance & overdue installment counts (zero N+1 queries)
        by_student_att, _ = get_attendance_rates(student_ids=student_ids)
        overdue_fee_map = {}
        for sch in InstallmentSchedule.objects.exclude(status__in=["PAID", "CANCELLED"]).filter(
            student_id__in=student_ids, due_date__lt=today
        ).only("student_id", "amount"):
            overdue_fee_map[sch.student_id] = overdue_fee_map.get(sch.student_id, Decimal("0.00")) + (sch.amount or Decimal("0.00"))

        rows = []
        kpis = {
            "total_students": 0,
            "active_students": 0,
            "overdue_course_students": 0,
            "fee_due_students": 0,
            "pending_cert_students": 0,
            "low_attendance_students": 0,
        }
        status_dist = {}
        cert_dist = {"Pending/Created": 0, "Printed (In Class)": 0, "Given": 0}
        att_buckets = {"75% & Above": 0, "50% – 74%": 0, "Below 50%": 0, "No Records": 0}

        for s in students_list:
            enrollments = list(s.enrollments.all())
            course_labels = [f"{sc.course.code} ({sc.get_status_display()})" for sc in enrollments if sc.course_id]
            has_overdue_course = any(getattr(sc, "is_overdue", False) for sc in enrollments)
            active_courses = sum(1 for sc in enrollments if sc.status == "ACTIVE")
            completed_courses = sum(1 for sc in enrollments if sc.status == "COMPLETED")

            # Attendance %
            att_info = by_student_att.get(s.pk)
            att_rate = att_info["rate"] if att_info else None
            is_low_att = att_rate is not None and att_rate < 75.0

            # Fees
            total_fee, paid_fee, remaining_fee = get_student_fee_totals(s)
            overdue_fee_amt = overdue_fee_map.get(s.pk, Decimal("0.00"))

            # Exams & Certificates across enrollments
            certs_given = 0
            certs_printed = 0
            certs_in_progress = 0
            exams_passed = 0
            exams_total = 0

            for sc in enrollments:
                for ex in sc.exams.all():
                    if ex.status == StudentExam.Status.COMPLETED:
                        exams_total += 1
                        if ex.is_passed:
                            exams_passed += 1
                    cert = getattr(ex, "certificate", None)
                    if cert:
                        if cert.status == Certificate.Status.GIVEN:
                            certs_given += 1
                        elif cert.status == Certificate.Status.PRINTED:
                            certs_printed += 1
                        else:
                            certs_in_progress += 1

            has_pending_cert = (certs_printed + certs_in_progress) > 0

            # Quick flag filtering
            if flag == "overdue_course" and not has_overdue_course:
                continue
            if flag == "fee_due" and remaining_fee <= 0:
                continue
            if flag == "low_attendance" and not is_low_att:
                continue
            if flag == "cert_pending" and not has_pending_cert:
                continue

            rows.append({
                "student": s,
                "counsellor": get_counsellor_label(s),
                "courses_display": ", ".join(course_labels) if course_labels else "—",
                "active_courses": active_courses,
                "completed_courses": completed_courses,
                "has_overdue_course": has_overdue_course,
                "att_rate": att_rate,
                "att_present": att_info["present"] if att_info else 0,
                "att_total": att_info["total"] if att_info else 0,
                "is_low_att": is_low_att,
                "total_fee": total_fee,
                "paid_fee": paid_fee,
                "remaining_fee": remaining_fee,
                "overdue_fee_amt": overdue_fee_amt,
                "exams_passed": exams_passed,
                "exams_total": exams_total,
                "certs_given": certs_given,
                "certs_printed": certs_printed,
                "certs_in_progress": certs_in_progress,
                "has_pending_cert": has_pending_cert,
            })

            kpis["total_students"] += 1
            if s.status == "ACTIVE":
                kpis["active_students"] += 1
            if has_overdue_course:
                kpis["overdue_course_students"] += 1
            if remaining_fee > 0:
                kpis["fee_due_students"] += 1
            if has_pending_cert:
                kpis["pending_cert_students"] += 1
            if is_low_att:
                kpis["low_attendance_students"] += 1

            st_label = s.get_status_display() if hasattr(s, "get_status_display") else s.status
            status_dist[st_label] = status_dist.get(st_label, 0) + 1
            cert_dist["Pending/Created"] += certs_in_progress
            cert_dist["Printed (In Class)"] += certs_printed
            cert_dist["Given"] += certs_given

            if att_rate is None:
                att_buckets["No Records"] += 1
            elif att_rate >= 75:
                att_buckets["75% & Above"] += 1
            elif att_rate >= 50:
                att_buckets["50% – 74%"] += 1
            else:
                att_buckets["Below 50%"] += 1

        if request.GET.get("export") == "csv":
            csv_rows = [
                [
                    r["student"].short_id,
                    r["student"].name,
                    r["student"].mobile_no,
                    r["student"].get_status_display() if hasattr(r["student"], "get_status_display") else r["student"].status,
                    r["counsellor"],
                    r["courses_display"],
                    "YES" if r["has_overdue_course"] else "NO",
                    f"{r['att_rate']}%" if r["att_rate"] is not None else "N/A",
                    f"{r['paid_fee']:.2f}",
                    f"{r['remaining_fee']:.2f}",
                    f"{r['overdue_fee_amt']:.2f}",
                    f"{r['exams_passed']}/{r['exams_total']}",
                    r["certs_given"],
                    r["certs_printed"],
                    r["certs_in_progress"],
                ]
                for r in rows
            ]
            return build_csv_response(
                filename=f"matrix_student_master_report_{today}.csv",
                headers=[
                    "Student ID", "Student Name", "Mobile", "Status", "Counsellor",
                    "Courses", "Overdue Course Deadline", "Attendance %",
                    "Paid Fee (INR)", "Remaining Fee (INR)", "Overdue Installment (INR)",
                    "Exams Passed/Total", "Certs Given", "Certs In Classroom", "Certs Pending/Created",
                ],
                rows=csv_rows,
            )

        charts_data = {
            "status": {"labels": list(status_dist.keys()), "values": list(status_dist.values())},
            "attendance": {"labels": list(att_buckets.keys()), "values": list(att_buckets.values())},
            "certificates": {"labels": list(cert_dist.keys()), "values": list(cert_dist.values())},
        }

        return render(
            request,
            self.template_name,
            {
                "is_manager": is_manager,
                "status_choices": Student._meta.get_field("status").choices,
                "courses": Course.objects.filter(is_active=True).order_by("name"),
                "counsellors": User.objects.filter(
                    groups__name__in=[RoleChoices.COUNSELLOR, RoleChoices.MANAGER], is_active=True
                ).distinct().order_by("first_name", "username") if is_manager else [],
                "trainers": User.objects.filter(
                    groups__name__in=[RoleChoices.TRAINER, RoleChoices.EXAM_MANAGER, RoleChoices.MANAGER], is_active=True
                ).distinct().order_by("first_name", "username") if is_manager else [],
                "selected_status": student_status,
                "selected_course": course_id,
                "selected_counsellor": counsellor_id,
                "selected_trainer": trainer_id,
                "selected_flag": flag,
                "q": q,
                "kpis": kpis,
                "rows": rows,
                "charts_data": charts_data,
            },
        )