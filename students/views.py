from decimal import Decimal
from django.core.exceptions import PermissionDenied
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import DeleteView, DetailView, ListView, UpdateView

from accounts.mixins import ManagerOnlyDeleteMixin, OwnRecordsQuerysetMixin, RoleRequiredMixin
from accounts.models import FeeChangeRequest, RoleChoices, QualificationChoices
from attendance.utils import build_student_attendance_calendar
from centers.models import Batch
from courses.models import Course
from enquiries.models import Enquiry
from exams.models import StudentExam
from whatsapp.models import RecipientType, WhatsAppLog
from whatsapp.services import (
    get_batch_transfer_log_map,
    get_provider,
    get_user_phone,
    normalize_phone,
    send_batch_transfer_approved_whatsapp,
)

from .forms import (
    CourseExtensionRequestForm,
    FeeChangeRequestCreateForm,
    InstallmentForm,
    InstallmentScheduleFormSet,
    StartPendingCourseForm,
    StudentAdmissionForm,
    StudentCounsellorEditForm,
    StudentCourseBatchForm,
    StudentCourseFormSet,
    StudentManagerEditForm,
    StudentTrainerEditForm,
    BatchTransferRequestForm
)
from .models import (
    CourseExtensionRequest,
    Installment,
    InstallmentSchedule,
    Student,
    StudentActivity,
    StudentCourse,
    BatchTransferRequest
)
from .utils import get_course_assigned_trainer_ids, get_matching_shifts_for_batch


def _renumber_student_schedules(student: Student):
    """Safely renumbers all remaining schedules in chronological due_date order."""
    all_schedules = list(student.installment_schedules.order_by("due_date", "pk"))
    for idx, sched in enumerate(all_schedules, start=1):
        if sched.schedule_no != idx:
            sched.schedule_no = idx
            sched.save(update_fields=["schedule_no"])


class StudentListView(OwnRecordsQuerysetMixin, ListView):
    model = Student
    template_name = "students/student_list.html"
    context_object_name = "students"
    bypass_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER]
    owner_lookup_map = {
        RoleChoices.COUNSELLOR: "counsellor",
        RoleChoices.TRAINER: "enrollments__trainer",
    }

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["qualification_choices"] = QualificationChoices.choices
        return context
    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("counsellor")
            .prefetch_related(
                "enrollments__course",
                "enrollments__center",
                "enrollments__batch",
                "enrollments__trainer",
            )
        )


class StudentDetailView(OwnRecordsQuerysetMixin, DetailView):
    model = Student
    template_name = "students/student_detail.html"
    context_object_name = "student"
    bypass_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.EXAM_MANAGER]
    owner_lookup_map = {
        RoleChoices.COUNSELLOR: "counsellor",
        RoleChoices.TRAINER: "enrollments__trainer",
    }

    def get_queryset(self):
        return super().get_queryset().select_related(
            "counsellor", "online_platform", "institution", "referred_by_trainer"
        )
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["installment_form"] = InstallmentForm()
        context["fee_request_form"] = FeeChangeRequestCreateForm()
        context["enrollments"] = (
            self.object.enrollments.select_related("course", "center", "batch", "trainer")
            .prefetch_related(
                "extension_requests",
                "transfer_requests__to_center",
                "transfer_requests__to_batch",
            )
        )
        context["installments"] = self.object.installments.select_related("collected_by")
        context["schedules"] = self.object.installment_schedules.order_by("schedule_no", "due_date")
        context["activities"] = self.object.activities.select_related("actor")
        context["pending_fee_requests"] = FeeChangeRequest.objects.filter(
            target_type=FeeChangeRequest.TargetType.COURSE_FEE,
            target_record_id=self.object.pk,
            status=FeeChangeRequest.Status.PENDING,
        )

        student_exams = list(
            StudentExam.objects.filter(student_course__student=self.object)
            .select_related(
                "session",
                "exam_type",
                "student_course__course",
                "student_course__trainer",
                "fee_collected_by",
                "certificate",
            )
            .order_by("-session__exam_date", "-created_at")
        )
        context["student_exams"] = student_exams
        context["cert_summary"] = {
            "given": sum(1 for ex in student_exams if hasattr(ex, "certificate") and ex.certificate.status == "GIVEN"),
            "in_classroom": sum(
                1 for ex in student_exams if hasattr(ex, "certificate") and ex.certificate.status == "PRINTED"
            ),
            "in_progress": sum(
                1
                for ex in student_exams
                if hasattr(ex, "certificate") and ex.certificate.status in ("NOT_CREATED", "CREATED")
            ),
        }

        try:
            year = int(self.request.GET.get("year")) if self.request.GET.get("year") else None
            month = int(self.request.GET.get("month")) if self.request.GET.get("month") else None
            enr_id = int(self.request.GET.get("course")) if self.request.GET.get("course") else None
        except ValueError:
            year = month = enr_id = None
        context.update(build_student_attendance_calendar(self.object, year, month, enr_id))
        return context


class StudentAdmissionView(RoleRequiredMixin, View):
    """Handles both Direct Admission and 1-Click Enquiry-to-Student Conversion."""
    template_name = "students/student_admission_form.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR]

    def _get_course_fee_map(self):
        return {str(c.pk): float(c.course_fee) for c in Course.objects.filter(is_active=True)}

    def get(self, request, enquiry_pk=None):
        initial = {}
        enquiry = None
        if enquiry_pk:
            enquiry = get_object_or_404(Enquiry, pk=enquiry_pk)
            if hasattr(enquiry, "converted_student"):
                messages.info(request, "This enquiry is already converted to a student.")
                return redirect("students:student_detail", pk=enquiry.converted_student.pk)
            initial = {
                "name": enquiry.name,
                "mobile_no": enquiry.mobile_no,
                "alt_mobile_no": enquiry.alt_mobile_no,
                "email": enquiry.email,
                "qualification": enquiry.qualification,
                "counsellor": enquiry.assigned_counsellor or request.user,
                # AddressMixin fields
                "room_or_chawl": enquiry.room_or_chawl,
                "building_name": enquiry.building_name,
                "area_or_road": enquiry.area_or_road,
                "landmark": enquiry.landmark,
                "town_or_locality": enquiry.town_or_locality,
                "city": enquiry.city,
                "state": enquiry.state,
                "pincode": enquiry.pincode,
                "address": enquiry.address,
                # Lead source & conditional attribution
                "lead_source": enquiry.source,
                "online_platform": enquiry.online_platform_id,
                "institution": enquiry.institution_id,
                "referred_by_trainer": enquiry.referred_by_trainer_id,
                "referred_by_student_name": enquiry.referred_by_student_name,
                "referred_by_student_id": enquiry.referred_by_student_id,
                "receipt_no": enquiry.receipt_no,
            }

        form = StudentAdmissionForm(initial=initial, user=request.user)
        course_formset = StudentCourseFormSet(prefix="courses")
        schedule_formset = InstallmentScheduleFormSet(prefix="schedules")

        return render(
            request,
            self.template_name,
            {
                "form": form,
                "course_formset": course_formset,
                "schedule_formset": schedule_formset,
                "enquiry": enquiry,
                "course_fee_map": self._get_course_fee_map(),
            },
        )

    @transaction.atomic
    def post(self, request, enquiry_pk=None):
        enquiry = None
        initial = {}
        if enquiry_pk:
            enquiry = get_object_or_404(Enquiry.objects.select_for_update(), pk=enquiry_pk)
            if hasattr(enquiry, "converted_student"):
                messages.info(request, "This enquiry is already converted to a student.")
                return redirect("students:student_detail", pk=enquiry.converted_student.pk)
            initial = {
                "online_platform": enquiry.online_platform_id,
                "institution": enquiry.institution_id,
                "referred_by_trainer": enquiry.referred_by_trainer_id,
                "receipt_no": enquiry.receipt_no,
            }

        form = StudentAdmissionForm(request.POST, request.FILES, initial=initial, user=request.user)
        course_formset = StudentCourseFormSet(request.POST, prefix="courses")
        schedule_formset = InstallmentScheduleFormSet(request.POST, prefix="schedules")

        if form.is_valid() and course_formset.is_valid() and schedule_formset.is_valid():
            student = form.save(commit=False)
            if enquiry:
                student.enquiry = enquiry
            if request.user.is_counsellor and not request.user.is_manager:
                student.counsellor = request.user

            valid_courses = [
                f.cleaned_data["course"]
                for f in course_formset.forms
                if f.cleaned_data and not f.cleaned_data.get("DELETE") and f.cleaned_data.get("course")
            ]
            if not valid_courses:
                form.add_error(None, "Please enroll the student in at least one course.")
                messages.error(request, "Please enroll the student in at least one course.")
            else:
                student.official_fee = sum((c.course_fee for c in valid_courses), Decimal("0.00"))
                student.is_fee_locked = True
                student.save()

                course_formset.instance = student
                course_formset.save()

                schedule_formset.instance = student
                schedules = schedule_formset.save(commit=False)
                for sched in schedules:
                    sched.student = student
                    sched.save()
                _renumber_student_schedules(student)

                init_amt = form.cleaned_data.get("initial_payment_amount") or Decimal("0.00")
                if init_amt > 0:
                    inst = Installment.objects.create(
                        student=student,
                        amount=init_amt,
                        payment_date=student.joining_date,
                        payment_mode=form.cleaned_data.get("initial_payment_mode") or Installment.PaymentMode.CASH,
                        remarks="Initial Admission Payment",
                        collected_by=request.user,
                    )
                    StudentActivity.objects.create(
                        student=student,
                        actor=request.user,
                        event_type=StudentActivity.EventType.FEE_PAID,
                        title=f"Initial Fee Paid: ₹{init_amt}",
                        detail=f"Receipt {inst.receipt_no} via {inst.get_payment_mode_display()}",
                    )

                if enquiry:
                    enquiry.status = Enquiry.Status.CONVERTED
                    enquiry.save(update_fields=["status", "updated_at"])

                source_note = f" | Source: {student.source_detail_display}" if student.source_detail_display else ""
                StudentActivity.objects.create(
                    student=student,
                    actor=request.user,
                    event_type=StudentActivity.EventType.ADMISSION,
                    title="Student Admitted",
                    detail=f"Courses: {', '.join(c.code for c in valid_courses)} | Final Fee: ₹{student.final_fee}{source_note}",
                )

                messages.success(request, f"Student {student.name} ({student.short_id}) registered successfully.")
                return redirect("students:student_detail", pk=student.pk)
        else:
            messages.error(request, "Could not save admission. Please check the highlighted fields below.")

        return render(
            request,
            self.template_name,
            {
                "form": form,
                "course_formset": course_formset,
                "schedule_formset": schedule_formset,
                "enquiry": enquiry,
                "course_fee_map": self._get_course_fee_map(),
            },
        )


class AddInstallmentView(RoleRequiredMixin, View):
    """Records a fee installment and logs StudentActivity."""
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR]

    def post(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        if not request.user.is_manager and student.counsellor != request.user:
            messages.error(request, "You can only record payments for your own students.")
            return redirect("students:student_list")

        form = InstallmentForm(request.POST)
        if form.is_valid():
            inst = form.save(commit=False)
            inst.student = student
            inst.collected_by = request.user
            inst.save()

            StudentActivity.objects.create(
                student=student,
                actor=request.user,
                event_type=StudentActivity.EventType.FEE_PAID,
                title=f"Installment #{inst.installment_no} Paid: ₹{inst.amount}",
                detail=f"Receipt: {inst.receipt_no} | Mode: {inst.get_payment_mode_display()}",
            )
            messages.success(request, f"Payment of ₹{inst.amount} recorded (Receipt {inst.receipt_no}).")
        else:
            messages.error(request, "Invalid installment details.")
        return redirect("students:student_detail", pk=student.pk)


class InstallmentReceiptView(RoleRequiredMixin, DetailView):
    model = Installment
    template_name = "students/receipt.html"
    context_object_name = "installment"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR]

    def get_queryset(self):
        qs = Installment.objects.select_related("student", "collected_by")
        if not self.request.user.is_manager:
            qs = qs.filter(student__counsellor=self.request.user)
        return qs


class StudentCourseUpdateView(RoleRequiredMixin, UpdateView):
    """
    Allows Manager to update Center, Batch, Trainer, Status, or Completion Date.
    Batch Manager & Course Manager can update Trainer/Status/Dates here, while Center/Batch
    transfers require Manager approval via SubmitBatchTransferView.
    """
    model = StudentCourse
    form_class = StudentCourseBatchForm
    template_name = "students/student_course_form.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.COURSE_MANAGER]

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pending_transfer"] = (
            self.object.transfer_requests.filter(status=BatchTransferRequest.Status.PENDING)
            .select_related("to_center", "to_batch")
            .first()
        )
        return context

    def form_valid(self, form):
        old_obj = StudentCourse.objects.select_related("center", "batch", "trainer").get(pk=self.object.pk)
        response = super().form_valid(form)
        new_obj = self.object

        changes = []
        old_b = old_obj.batch.name if old_obj.batch else "None"
        new_b = new_obj.batch.name if new_obj.batch else "None"
        if old_b != new_b:
            changes.append(f"Batch: {old_b} -> {new_b}")

        old_c = old_obj.center.name if old_obj.center else "None"
        new_c = new_obj.center.name if new_obj.center else "None"
        if old_c != new_c:
            changes.append(f"Center: {old_c} -> {new_c}")

        old_t = old_obj.trainer.username if old_obj.trainer else "None"
        new_t = new_obj.trainer.username if new_obj.trainer else "None"
        if old_t != new_t:
            changes.append(f"Trainer: {old_t} -> {new_t}")

        if old_obj.status != new_obj.status:
            changes.append(f"Status: {old_obj.get_status_display()} -> {new_obj.get_status_display()}")

        if changes:
            if old_obj.batch_id != new_obj.batch_id or old_obj.center_id != new_obj.center_id:
                event = StudentActivity.EventType.BATCH_CHANGED
            elif old_obj.trainer_id != new_obj.trainer_id:
                event = StudentActivity.EventType.TRAINER_CHANGED
            else:
                event = StudentActivity.EventType.STATUS_CHANGED

            StudentActivity.objects.create(
                student=new_obj.student,
                actor=self.request.user,
                event_type=event,
                title=f"Updated {new_obj.course.code} Schedule",
                detail=" | ".join(changes),
            )
            messages.success(self.request, "Schedule updated and logged in Student Activity.")
        return response

    def get_success_url(self):
        return reverse_lazy("students:student_detail", kwargs={"pk": self.object.student.pk})


class SubmitFeeChangeRequestView(RoleRequiredMixin, View):
    """Counsellor submits a request to Manager to change a locked student fee."""
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COUNSELLOR]

    def post(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        if not request.user.is_manager and student.counsellor != request.user:
            messages.error(request, "You can only request fee changes for your own students.")
            return redirect("students:student_list")

        form = FeeChangeRequestCreateForm(request.POST)
        if form.is_valid():
            req = form.save(commit=False)
            req.requested_by = request.user
            req.target_type = FeeChangeRequest.TargetType.COURSE_FEE
            req.target_record_id = student.pk
            req.current_amount = student.final_fee
            req.save()
            messages.success(request, "Fee change request sent to Manager for approval.")
        else:
            messages.error(request, "Please provide a valid requested amount and reason.")
        return redirect("students:student_detail", pk=student.pk)


class FeeChangeRequestListView(RoleRequiredMixin, ListView):
    model = FeeChangeRequest
    template_name = "students/fee_change_list.html"
    context_object_name = "requests"
    allowed_roles = [RoleChoices.MANAGER]

    def get_queryset(self):
        return FeeChangeRequest.objects.select_related("requested_by", "reviewed_by")


class FeeChangeRequestReviewView(RoleRequiredMixin, View):
    """Manager approves or rejects a FeeChangeRequest and updates Student.final_fee."""
    allowed_roles = [RoleChoices.MANAGER]

    @transaction.atomic
    def post(self, request, pk):
        fee_req = get_object_or_404(FeeChangeRequest, pk=pk, status=FeeChangeRequest.Status.PENDING)
        action = request.POST.get("action")
        remarks = request.POST.get("manager_remarks", "").strip()

        if action == "approve":
            student = get_object_or_404(Student, pk=fee_req.target_record_id)
            old_fee = student.final_fee
            new_fee = fee_req.requested_amount

            student.discount_percent = Decimal("0.00")
            if new_fee <= student.official_fee:
                student.discount_cash = student.official_fee - new_fee
            else:
                student.official_fee = new_fee
                student.discount_cash = Decimal("0.00")
            student.save()

            fee_req.status = FeeChangeRequest.Status.APPROVED
            fee_req.reviewed_by = request.user
            fee_req.manager_remarks = remarks
            fee_req.reviewed_at = timezone.now()
            fee_req.save()

            StudentActivity.objects.create(
                student=student,
                actor=request.user,
                event_type=StudentActivity.EventType.FEE_CHANGED,
                title=f"Fee Approved: ₹{old_fee} -> ₹{new_fee}",
                detail=f"Requested by {fee_req.requested_by.username}. Reason: {fee_req.reason}",
            )
            messages.success(request, f"Approved fee change for {student.name}.")

        elif action == "reject":
            fee_req.status = FeeChangeRequest.Status.REJECTED
            fee_req.reviewed_by = request.user
            fee_req.manager_remarks = remarks
            fee_req.reviewed_at = timezone.now()
            fee_req.save()
            messages.info(request, "Fee change request rejected.")

        next_url = (request.POST.get("next") or "").strip()
        if next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect("students:fee_change_list")


class StudentDeleteView(ManagerOnlyDeleteMixin, DeleteView):
    model = Student
    template_name = "students/confirm_delete.html"
    success_url = reverse_lazy("students:student_list")


class StudentManagerUpdateView(RoleRequiredMixin, View):
    """Manager-only full edit for Student profile, courses, fees, discounts, and installment schedules."""
    template_name = "students/student_edit_form.html"
    allowed_roles = [RoleChoices.MANAGER]

    def _get_course_fee_map(self):
        return {str(c.pk): float(c.course_fee) for c in Course.objects.filter(is_active=True)}

    def get(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        form = StudentManagerEditForm(instance=student)
        course_formset = StudentCourseFormSet(instance=student, prefix="courses")
        schedule_formset = InstallmentScheduleFormSet(instance=student, prefix="schedules")

        return render(
            request,
            self.template_name,
            {
                "student": student,
                "form": form,
                "course_formset": course_formset,
                "schedule_formset": schedule_formset,
                "course_fee_map": self._get_course_fee_map(),
            },
        )

    @transaction.atomic
    def post(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        old_final_fee = student.final_fee
        old_disc_pct = student.discount_percent
        old_disc_cash = student.discount_cash

        form = StudentManagerEditForm(request.POST, request.FILES, instance=student)
        course_formset = StudentCourseFormSet(request.POST, instance=student, prefix="courses")
        schedule_formset = InstallmentScheduleFormSet(request.POST, instance=student, prefix="schedules")

        if form.is_valid() and course_formset.is_valid() and schedule_formset.is_valid():
            updated_student = form.save()
            course_formset.save()

            # Save new/edited schedules, delete removed ones, then renumber all schedules cleanly
            schedules = schedule_formset.save(commit=False)
            for obj in schedule_formset.deleted_objects:
                obj.delete()
            for sched in schedules:
                sched.student = updated_student
                sched.save()
            _renumber_student_schedules(updated_student)

            if (
                old_final_fee != updated_student.final_fee
                or old_disc_pct != updated_student.discount_percent
                or old_disc_cash != updated_student.discount_cash
            ):
                StudentActivity.objects.create(
                    student=updated_student,
                    actor=request.user,
                    event_type=StudentActivity.EventType.FEE_CHANGED,
                    title=f"Manager Edited Fee: ₹{old_final_fee} -> ₹{updated_student.final_fee}",
                    detail=(
                        f"Official: ₹{updated_student.official_fee} | "
                        f"Discount: {updated_student.discount_percent}% + ₹{updated_student.discount_cash}"
                    ),
                )

            messages.success(request, f"Updated admission details for {updated_student.name}.")
            return redirect("students:student_detail", pk=updated_student.pk)

        messages.error(request, "Could not save changes. Please review the highlighted form or course errors below.")
        return render(
            request,
            self.template_name,
            {
                "student": student,
                "form": form,
                "course_formset": course_formset,
                "schedule_formset": schedule_formset,
                "course_fee_map": self._get_course_fee_map(),
            },
        )


class StudentProfileUpdateView(OwnRecordsQuerysetMixin, UpdateView):
    """
    Allows Counsellors to edit student records (excluding fees) and
    Trainers to edit basic profile info (excluding fees) for their own students.
    """
    model = Student
    template_name = "students/student_profile_edit_form.html"
    owner_lookup_map = {
        RoleChoices.COUNSELLOR: "counsellor",
        RoleChoices.TRAINER: "enrollments__trainer",
    }

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.is_manager:
            return redirect("students:student_update", pk=kwargs["pk"])
        return super().dispatch(request, *args, **kwargs)

    def get_form_class(self):
        if self.request.user.is_counsellor:
            return StudentCounsellorEditForm
        return StudentTrainerEditForm

    def form_valid(self, form):
        changed_fields = form.changed_data
        response = super().form_valid(form)
        if changed_fields:
            StudentActivity.objects.create(
                student=self.object,
                actor=self.request.user,
                event_type=StudentActivity.EventType.STATUS_CHANGED,
                title="Student Profile Updated",
                detail=f"Updated fields: {', '.join(changed_fields)}",
            )
            messages.success(self.request, f"Updated profile for {self.object.name}.")
        return response

    def get_success_url(self):
        return reverse_lazy("students:student_detail", kwargs={"pk": self.object.pk})


class CourseProgressTrackerView(RoleRequiredMixin, ListView):
    """
    Tracks every student's individual courses: Pending, Ongoing, On Hold (Holiday), Overdue, or Completed.
    """
    model = StudentCourse
    template_name = "students/course_tracker.html"
    context_object_name = "enrollments"
    allowed_roles = [
        RoleChoices.MANAGER,
        RoleChoices.COURSE_MANAGER,
        RoleChoices.BATCH_MANAGER,
        RoleChoices.TRAINER,
        RoleChoices.COUNSELLOR,
    ]

    def get_queryset(self):
        qs = (StudentCourse.objects.
        select_related("student", "course", "center", "batch", "trainer").
        prefetch_related("transfer_requests__to_center", "transfer_requests__to_batch"))
        user = self.request.user
        if not (user.is_manager or user.is_course_manager or user.is_batch_manager):
            f = Q()
            if user.is_counsellor:
                f |= Q(student__counsellor=user)
            if user.is_trainer:
                f |= Q(trainer=user)
            qs = qs.filter(f).distinct()

        status = (self.request.GET.get("status") or "").strip()
        raw_course_id = (self.request.GET.get("course") or "").strip()
        q = (self.request.GET.get("q") or "").strip()

        if status == "OVERDUE":
            qs = qs.filter(
                status=StudentCourse.Status.ACTIVE,
                expected_end_date__lt=timezone.localdate(),
                completion_date__isnull=True,
            )
        elif status:
            qs = qs.filter(status=status)

        if raw_course_id.isdigit():
            qs = qs.filter(course_id=int(raw_course_id))
        if q:
            qs = qs.filter(Q(student__name__icontains=q) | Q(student__mobile_no__icontains=q))

        return qs.order_by("status", "expected_end_date", "student__name")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        enrollments = list(context["enrollments"])

        student_ids = {sc.student_id for sc in enrollments}
        wa_map = {}
        if student_ids:
            for log in (
                    WhatsAppLog.objects.filter(
                        student_id__in=student_ids,
                        event_code__in=("COURSE_EXTENSION_ALERT", "BATCH_TRAINER_ASSIGNED"),
                    )
                            .select_related("sent_by")
                            .order_by("-sent_at")
            ):
                key = (log.student_id, log.event_code)
                if key not in wa_map:
                    sender = (
                        (log.sent_by.get_full_name() or log.sent_by.username)
                        if log.sent_by
                        else "Auto"
                    )
                    wa_map[key] = (log.sent_at, sender)

        for sc in enrollments:
            target_event = "COURSE_EXTENSION_ALERT" if sc.is_overdue else "BATCH_TRAINER_ASSIGNED"
            hit = wa_map.get((sc.student_id, target_event))
            sc.last_wa_sent_at, sc.last_wa_sent_by = hit if hit else (None, "")

        context["enrollments"] = enrollments
        context["courses"] = Course.objects.filter(is_active=True)
        context["selected_status"] = self.request.GET.get("status", "")
        context["selected_course"] = self.request.GET.get("course", "")
        context["q"] = self.request.GET.get("q", "")
        context["pending_ext_count"] = CourseExtensionRequest.objects.filter(
            status=CourseExtensionRequest.Status.PENDING
        ).count()
        context["pending_transfer_count"] = BatchTransferRequest.objects.filter(
            status=BatchTransferRequest.Status.PENDING
        ).count()
        return context


class StartPendingCourseView(RoleRequiredMixin, UpdateView):
    """Starts a Pending secondary course by assigning Center, Batch, Trainer, and Start Date."""
    model = StudentCourse
    form_class = StartPendingCourseForm
    template_name = "students/start_course_form.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER]

    def get_initial(self):
        return {"start_date": timezone.localdate()}

    def get_success_url(self):
        return (
            self.request.POST.get("next")
            or self.request.GET.get("next")
            or reverse_lazy("students:course_tracker")
        )

    def get_queryset(self):
        return StudentCourse.objects.filter(status=StudentCourse.Status.PENDING)

    def form_valid(self, form):
        sc = form.save(commit=False)
        sc.status = StudentCourse.Status.ACTIVE
        sc.save()

        expected_str = sc.expected_end_date.strftime("%d %b %Y") if sc.expected_end_date else "TBD"
        StudentActivity.objects.create(
            student=sc.student,
            actor=self.request.user,
            event_type=StudentActivity.EventType.BATCH_CHANGED,
            title=f"Started Course: {sc.course.code}",
            detail=(
                f"Center: {sc.center.name} | Batch: {sc.batch.name} | "
                f"Expected End: {expected_str} ({sc.total_working_days} working days)"
            ),
        )
        messages.success(self.request, f"Started {sc.course.name} for {sc.student.name}.")
        return redirect(self.get_success_url())


class ResumeCourseView(RoleRequiredMixin, View):
    """Resumes an ON_HOLD course (after holiday/pause) back to Ongoing (ACTIVE)."""
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.TRAINER, RoleChoices.COURSE_MANAGER]

    def post(self, request, pk):
        sc = get_object_or_404(StudentCourse, pk=pk, status=StudentCourse.Status.ON_HOLD)
        sc.status = StudentCourse.Status.ACTIVE
        sc.save()

        expected_str = sc.expected_end_date.strftime("%d %b %Y") if sc.expected_end_date else "TBD"
        StudentActivity.objects.create(
            student=sc.student,
            actor=request.user,
            event_type=StudentActivity.EventType.STATUS_CHANGED,
            title=f"Resumed Course: {sc.course.code}",
            detail=f"Returned from On-Hold. Expected End: {expected_str}",
        )
        messages.success(request, f"{sc.course.name} for {sc.student.name} is now Ongoing.")
        return redirect(request.POST.get("next") or "students:course_tracker")


class SubmitCourseExtensionView(RoleRequiredMixin, View):
    """
    - Course Manager & Manager: extension is applied immediately.
    - Trainer, Batch Manager, Counsellor: creates a pending CourseExtensionRequest.
    """
    template_name = "students/extension_request_form.html"
    allowed_roles = [
        RoleChoices.MANAGER,
        RoleChoices.COURSE_MANAGER,
        RoleChoices.BATCH_MANAGER,
        RoleChoices.TRAINER,
        RoleChoices.COUNSELLOR,
    ]

    def get(self, request, pk):
        sc = get_object_or_404(StudentCourse, pk=pk)
        return render(request, self.template_name, {"sc": sc, "form": CourseExtensionRequestForm()})

    @transaction.atomic
    def post(self, request, pk):
        sc = get_object_or_404(StudentCourse, pk=pk)
        form = CourseExtensionRequestForm(request.POST)
        if form.is_valid():
            ext = form.save(commit=False)
            ext.student_course = sc
            ext.requested_by = request.user

            if request.user.is_manager or request.user.is_course_manager:
                ext.status = CourseExtensionRequest.Status.APPROVED
                ext.reviewed_by = request.user
                ext.reviewed_at = timezone.now()
                ext.save()

                sc.approved_extended_days += ext.extra_days
                sc.save()

                expected_str = sc.expected_end_date.strftime("%d %b %Y") if sc.expected_end_date else "TBD"
                StudentActivity.objects.create(
                    student=sc.student,
                    actor=request.user,
                    event_type=StudentActivity.EventType.STATUS_CHANGED,
                    title=f"Extended {sc.course.code} by +{ext.extra_days} working days",
                    detail=f"New Expected End: {expected_str}. Reason: {ext.reason}",
                )
                messages.success(request, f"Extended {sc.course.code} by {ext.extra_days} working days.")
            else:
                ext.save()
                messages.success(request, "Extension request sent to Course Manager & Manager for approval.")

            return redirect(request.GET.get("next") or "students:course_tracker")

        return render(request, self.template_name, {"sc": sc, "form": form})


class CourseExtensionListView(RoleRequiredMixin, ListView):
    model = CourseExtensionRequest
    template_name = "students/extension_request_list.html"
    context_object_name = "requests"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COURSE_MANAGER]

    def get_queryset(self):
        return CourseExtensionRequest.objects.select_related(
            "student_course__student", "student_course__course", "requested_by", "reviewed_by"
        )


class CourseExtensionReviewView(RoleRequiredMixin, View):
    """Course Manager & Manager approve or reject manual course duration extensions."""
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COURSE_MANAGER]

    @transaction.atomic
    def post(self, request, pk):
        ext = get_object_or_404(CourseExtensionRequest, pk=pk, status=CourseExtensionRequest.Status.PENDING)
        action = request.POST.get("action")
        remarks = request.POST.get("manager_remarks", "").strip()

        if action == "approve":
            sc = ext.student_course
            sc.approved_extended_days += ext.extra_days
            sc.save()

            ext.status = CourseExtensionRequest.Status.APPROVED
            ext.reviewed_by = request.user
            ext.manager_remarks = remarks
            ext.reviewed_at = timezone.now()
            ext.save()

            expected_str = sc.expected_end_date.strftime("%d %b %Y") if sc.expected_end_date else "TBD"
            StudentActivity.objects.create(
                student=sc.student,
                actor=request.user,
                event_type=StudentActivity.EventType.STATUS_CHANGED,
                title=f"Course Extension Approved: {sc.course.code} (+{ext.extra_days} working days)",
                detail=f"New Expected End: {expected_str}. Reason: {ext.reason}",
            )
            messages.success(request, f"Approved +{ext.extra_days} working days for {sc.student.name}.")

        elif action == "reject":
            ext.status = CourseExtensionRequest.Status.REJECTED
            ext.reviewed_by = request.user
            ext.manager_remarks = remarks
            ext.reviewed_at = timezone.now()
            ext.save()
            messages.info(request, "Extension request rejected.")

        next_url = (request.POST.get("next") or "").strip()
        if next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect("students:extension_list")

class SubmitBatchTransferView(RoleRequiredMixin, View):
    """
    Center / Batch Transfer workflow:
    - Manager: applies immediately, records APPROVED request, and logs StudentActivity.
    - Batch Manager, Course Manager, Trainer (own courses), Counsellor (own students):
      creates a PENDING BatchTransferRequest for Manager approval.
    """
    template_name = "students/batch_transfer_form.html"
    allowed_roles = [
        RoleChoices.MANAGER,
        RoleChoices.BATCH_MANAGER,
        RoleChoices.COURSE_MANAGER,
        RoleChoices.TRAINER,
        RoleChoices.COUNSELLOR,
    ]

    def _get_authorized_enrollment(self, request, pk) -> StudentCourse:
        sc = get_object_or_404(
            StudentCourse.objects.select_related("student", "course", "center", "batch", "trainer"),
            pk=pk,
        )
        user = request.user
        if user.is_manager or user.is_batch_manager or user.is_course_manager:
            return sc
        allowed = (
            (user.is_trainer and sc.trainer_id == user.pk)
            or (user.is_counsellor and sc.student.counsellor_id == user.pk)
        )
        if not allowed:
            raise PermissionDenied("You can only request batch transfers for your own assigned students.")
        return sc

    def _next_url(self, request, sc):
        return (
            request.POST.get("next")
            or request.GET.get("next")
            or reverse_lazy("students:student_detail", kwargs={"pk": sc.student_id})
        )

    def get(self, request, pk):
        sc = self._get_authorized_enrollment(request, pk)
        if sc.status in (StudentCourse.Status.COMPLETED, StudentCourse.Status.DROPPED):
            messages.error(request, "Cannot transfer a completed or dropped course.")
            return redirect(self._next_url(request, sc))

        pending_req = (
            sc.transfer_requests.filter(status=BatchTransferRequest.Status.PENDING)
            .select_related("to_center", "to_batch", "to_trainer", "requested_by")
            .first()
        )
        form = BatchTransferRequestForm(student_course=sc)
        return render(
            request,
            self.template_name,
            {
                "sc": sc,
                "form": form,
                "pending_req": pending_req,
                "next_url": self._next_url(request, sc),
            },
        )

    @transaction.atomic
    def post(self, request, pk):
        sc = self._get_authorized_enrollment(request, pk)
        next_url = self._next_url(request, sc)

        if sc.status in (StudentCourse.Status.COMPLETED, StudentCourse.Status.DROPPED):
            messages.error(request, "Cannot transfer a completed or dropped course.")
            return redirect(next_url)

        pending_req = sc.transfer_requests.filter(status=BatchTransferRequest.Status.PENDING).first()
        if pending_req and not request.user.is_manager:
            messages.warning(
                request,
                "A batch/center transfer request is already pending Manager approval for this course.",
            )
            return redirect(next_url)

        form = BatchTransferRequestForm(request.POST, student_course=sc)
        if form.is_valid():
            new_center = form.cleaned_data["center"]
            new_batch = form.cleaned_data["batch"]
            new_trainer = form.cleaned_data["trainer"]
            reason = form.cleaned_data["reason"]

            old_center, old_batch, old_trainer = sc.center, sc.batch, sc.trainer

            req = BatchTransferRequest(
                student_course=sc,
                requested_by=request.user,
                from_center=old_center,
                from_batch=old_batch,
                from_trainer=old_trainer,
                to_center=new_center,
                to_batch=new_batch,
                to_trainer=new_trainer,
                reason=reason,
            )

            if request.user.is_manager:
                req.status = BatchTransferRequest.Status.APPROVED
                req.reviewed_by = request.user
                req.reviewed_at = timezone.now()
                req.save()

                sc.center = new_center
                sc.batch = new_batch
                sc.trainer = new_trainer
                sc.save()

                old_c = old_center.name if old_center else "None"
                old_b = old_batch.name if old_batch else "None"
                old_t = (old_trainer.get_full_name() or old_trainer.username) if old_trainer else "Unassigned"
                new_t = (new_trainer.get_full_name() or new_trainer.username) if new_trainer else "Unassigned"

                StudentActivity.objects.create(
                    student=sc.student,
                    actor=request.user,
                    event_type=StudentActivity.EventType.BATCH_CHANGED,
                    title=f"Transferred {sc.course.code} Batch/Center",
                    detail=(
                        f"Center: {old_c} -> {new_center.name} | "
                        f"Batch: {old_b} -> {new_batch.name} | "
                        f"Trainer: {old_t} -> {new_t} | Reason: {reason}"
                    ),
                )
                messages.success(
                    request,
                    f"Transferred {sc.student.name} ({sc.course.code}) to {new_center.name} — {new_batch.name}.",
                )
            else:
                req.save()
                messages.success(
                    request,
                    "Batch/Center transfer request sent to Manager for approval.",
                )
            return redirect(next_url)

        return render(
            request,
            self.template_name,
            {
                "sc": sc,
                "form": form,
                "pending_req": pending_req,
                "next_url": next_url,
            },
        )


class BatchTransferListView(RoleRequiredMixin, ListView):
    """Manager-only approval queue for Center & Batch transfer requests."""
    model = BatchTransferRequest
    template_name = "students/batch_transfer_list.html"
    context_object_name = "requests"
    allowed_roles = [RoleChoices.MANAGER]

    def get_queryset(self):
        qs = BatchTransferRequest.objects.select_related(
            "student_course__student",
            "student_course__course",
            "from_center",
            "from_batch",
            "from_trainer",
            "to_center",
            "to_batch",
            "to_trainer",
            "to_trainer__employee_profile",
            "requested_by",
            "reviewed_by",
        )
        status = (self.request.GET.get("status") or "").strip()
        if status in BatchTransferRequest.Status.values:
            qs = qs.filter(status=status)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        req_list = list(context["requests"])
        approved_ids = [r.pk for r in req_list if r.status == BatchTransferRequest.Status.APPROVED]
        wa_log_map = get_batch_transfer_log_map(approved_ids)

        for r in req_list:
            st = r.student_course.student
            r.has_student_phone = bool(normalize_phone(st.mobile_no))
            r.has_guardian_phone = bool(normalize_phone(st.guardian_mobile))
            r.has_trainer_phone = bool(r.to_trainer and normalize_phone(get_user_phone(r.to_trainer)))
            r.student_wa_log = wa_log_map.get((r.pk, RecipientType.STUDENT))
            r.guardian_wa_log = wa_log_map.get((r.pk, RecipientType.GUARDIAN))
            r.trainer_wa_log = wa_log_map.get((r.pk, RecipientType.TRAINER))

        context["requests"] = req_list
        context["wa_provider"] = get_provider()
        context["selected_status"] = self.request.GET.get("status", "")
        context["pending_count"] = BatchTransferRequest.objects.filter(
            status=BatchTransferRequest.Status.PENDING
        ).count()
        return context


class BatchTransferReviewView(RoleRequiredMixin, View):
    """Manager approves or rejects a pending BatchTransferRequest atomically."""
    allowed_roles = [RoleChoices.MANAGER]

    @transaction.atomic
    def post(self, request, pk):
        req = get_object_or_404(
            BatchTransferRequest.objects.select_for_update().select_related(
                "student_course__student",
                "student_course__course",
                "to_center",
                "to_batch",
                "to_trainer",
                "requested_by",
            ),
            pk=pk,
            status=BatchTransferRequest.Status.PENDING,
        )
        action = request.POST.get("action")
        remarks = (request.POST.get("manager_remarks") or "").strip()

        if action == "approve":
            sc = StudentCourse.objects.select_for_update().select_related(
                "center", "batch", "trainer", "student", "course"
            ).get(pk=req.student_course_id)

            old_c = sc.center.name if sc.center else "None"
            old_b = sc.batch.name if sc.batch else "None"
            old_t = (sc.trainer.get_full_name() or sc.trainer.username) if sc.trainer else "Unassigned"
            new_t = (req.to_trainer.get_full_name() or req.to_trainer.username) if req.to_trainer else "Unassigned"

            sc.center = req.to_center
            sc.batch = req.to_batch
            sc.trainer = req.to_trainer
            sc.save()

            req.status = BatchTransferRequest.Status.APPROVED
            req.reviewed_by = request.user
            req.manager_remarks = remarks
            req.reviewed_at = timezone.now()
            req.save()

            StudentActivity.objects.create(
                student=sc.student,
                actor=request.user,
                event_type=StudentActivity.EventType.BATCH_CHANGED,
                title=f"Batch Transfer Approved: {sc.course.code}",
                detail=(
                    f"Center: {old_c} -> {req.to_center.name} | "
                    f"Batch: {old_b} -> {req.to_batch.name} | "
                    f"Trainer: {old_t} -> {new_t} | "
                    f"Requested by {req.requested_by.username}. Reason: {req.reason}"
                ),
            )
            messages.success(
                request,
                f"Approved transfer for {sc.student.name} ({sc.course.code}) to {req.to_center.name} — {req.to_batch.name}.",
            )

        elif action == "reject":
            req.status = BatchTransferRequest.Status.REJECTED
            req.reviewed_by = request.user
            req.manager_remarks = remarks
            req.reviewed_at = timezone.now()
            req.save()
            messages.info(request, f"Rejected transfer request for {req.student_course.student.name}.")

        return redirect(request.POST.get("next") or "students:batch_transfer_list")

class BatchTransferNotifyView(RoleRequiredMixin, View):
    """1-click WhatsApp notification to Student, Guardian, or New Trainer after Manager approval."""
    allowed_roles = [RoleChoices.MANAGER]

    def post(self, request, pk):
        req = get_object_or_404(
            BatchTransferRequest.objects.select_related(
                "student_course__student",
                "student_course__course",
                "from_center",
                "from_batch",
                "to_center",
                "to_batch",
                "to_trainer",
                "to_trainer__employee_profile",
            ),
            pk=pk,
            status=BatchTransferRequest.Status.APPROVED,
        )
        recipient_type = (request.POST.get("recipient_type") or RecipientType.STUDENT).strip()
        result = send_batch_transfer_approved_whatsapp(
            req,
            recipient_type=recipient_type,
            sent_by=request.user,
        )

        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse(result, status=200 if result.get("ok") else 400)

        if result.get("ok"):
            if result.get("provider") == "wa_me" and result.get("wa_url"):
                return redirect(result["wa_url"])
            target_label = {
                RecipientType.TRAINER: "new trainer",
                RecipientType.GUARDIAN: "parent",
            }.get(recipient_type, "student")
            messages.success(
                request,
                f"Sent batch transfer notification to {target_label} for {req.student_course.student.name}.",
            )
        else:
            messages.error(request, result.get("error") or "Could not send WhatsApp notification.")

        return redirect("students:batch_transfer_list")

class AvailableTrainersAPIView(LoginRequiredMixin, View):
    """
    GET /students/api/available-trainers/?batch_id=<id>&center_id=<id>&course_id=<id>
    Returns JSON list of active faculty whose shift covers the selected batch (and center)
    and who are assigned to teach the selected course (if trainers are mapped to that course).
    """

    def get(self, request):
        raw_batch_id = (request.GET.get("batch_id") or "").strip()
        raw_center_id = (request.GET.get("center_id") or "").strip()
        raw_course_id = (request.GET.get("course_id") or "").strip()

        if not raw_batch_id.isdigit():
            return JsonResponse({"trainers": [], "batch_selected": False, "course_filtered": False})

        batch = Batch.objects.filter(pk=int(raw_batch_id)).first()
        if not batch:
            return JsonResponse({"trainers": [], "batch_selected": False, "course_filtered": False})

        center_id = int(raw_center_id) if raw_center_id.isdigit() else None
        course_id = int(raw_course_id) if raw_course_id.isdigit() else None
        course_filtered = bool(course_id and get_course_assigned_trainer_ids(course_id))

        shifts_qs = get_matching_shifts_for_batch(batch, center_id=center_id, course_id=course_id)

        seen = set()
        trainers_data = []
        for sh in shifts_qs:
            if sh.staff_id in seen:
                continue
            seen.add(sh.staff_id)
            full_name = sh.staff.get_full_name().strip() or sh.staff.username
            timing = f"{sh.start_time.strftime('%I:%M %p')}–{sh.end_time.strftime('%I:%M %p')}"
            trainers_data.append({
                "id": sh.staff_id,
                "name": full_name,
                "label": f"{full_name} ({sh.shift_label}: {timing})",
            })

        return JsonResponse({
            "batch_selected": True,
            "course_filtered": course_filtered,
            "trainers": trainers_data,
        })