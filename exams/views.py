from datetime import datetime
from decimal import Decimal
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices, User
from students.models import StudentActivity
from .forms import (
    ExamManagerEvaluateForm,
    ExamSessionForm,
    ExamTypeForm,
    StudentExamRegistrationForm,
    TrainerFeeHandoverForm,
)
from .models import ExamSession, ExamType, StudentExam, TrainerFeeHandover


class ExamSessionListView(RoleRequiredMixin, ListView):
    """Main /exams/ page: lists scheduled & completed Exam Sessions + quick links."""
    model = ExamSession
    template_name = "exams/session_list.html"
    context_object_name = "sessions"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER, RoleChoices.TRAINER]

    def get_queryset(self):
        qs = ExamSession.objects.select_related("assigned_trainer", "center").annotate(
            total_students=Count("student_exams", filter=~Q(student_exams__status=StudentExam.Status.CANCELLED)),
            completed_students=Count("student_exams", filter=Q(student_exams__status=StudentExam.Status.COMPLETED)),
            passed_students=Count("student_exams", filter=Q(student_exams__is_passed=True)),
        )
        status = self.request.GET.get("status") or ""
        trainer_id = self.request.GET.get("trainer") or ""
        if status:
            qs = qs.filter(status=status)
        if trainer_id:
            qs = qs.filter(assigned_trainer_id=trainer_id)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["selected_status"] = self.request.GET.get("status", "")
        context["selected_trainer"] = self.request.GET.get("trainer", "")
        context["trainers"] = User.objects.filter(
            groups__name__in=[RoleChoices.TRAINER, RoleChoices.EXAM_MANAGER, RoleChoices.MANAGER],
            is_active=True,
        ).distinct().order_by("first_name", "username")

        active_exams = StudentExam.objects.exclude(status=StudentExam.Status.CANCELLED)
        taken_total = active_exams.filter(
            exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER
        ).aggregate(total=Sum("exam_fee"))["total"] or Decimal("0.00")
        handover_total = TrainerFeeHandover.objects.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

        context["summary"] = {
            "registered_pending": active_exams.filter(status=StudentExam.Status.REGISTERED).count(),
            "taken_by_trainers": taken_total,
            "given_to_manager": handover_total,
            "pending_with_trainers": taken_total - handover_total,
            "included_in_main": active_exams.filter(exam_fee_status=StudentExam.FeeStatus.INCLUDED_IN_MAIN).count(),
        }
        return context


class ExamSessionCreateView(RoleRequiredMixin, CreateView):
    model = ExamSession
    form_class = ExamSessionForm
    template_name = "exams/session_form.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        messages.success(self.request, f"Scheduled exam session '{form.instance.title}'.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy("exams:session_detail", kwargs={"pk": self.object.pk})


class ExamSessionUpdateView(RoleRequiredMixin, UpdateView):
    model = ExamSession
    form_class = ExamSessionForm
    template_name = "exams/session_form.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]

    def get_success_url(self):
        return reverse_lazy("exams:session_detail", kwargs={"pk": self.object.pk})


class ExamSessionDetailView(RoleRequiredMixin, View):
    """
    Live Session Sheet:
    - Displays all students registered in this session with their assigned Practical Topic.
    - Assigned Session Trainer, Exam Manager, and Manager can enter Theory (30) + Practical (70)
      marks for ALL students in the session and save in one click.
    """
    template_name = "exams/session_detail.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER, RoleChoices.TRAINER]

    def _can_enter_marks(self, user, session) -> bool:
        return user.is_manager or user.is_exam_manager or (session.assigned_trainer_id == user.pk)

    def get(self, request, pk):
        session = get_object_or_404(
            ExamSession.objects.select_related("assigned_trainer", "center"), pk=pk
        )
        exams = session.student_exams.select_related(
            "exam_type",
            "student_course__student",
            "student_course__course",
            "student_course__trainer",
            "fee_collected_by",
            "certificate",
        ).order_by("student_course__student__name")

        return render(
            request,
            self.template_name,
            {
                "session": session,
                "exams": exams,
                "can_enter_marks": self._can_enter_marks(request.user, session),
            },
        )

    def post(self, request, pk):
        session = get_object_or_404(ExamSession, pk=pk)
        if not self._can_enter_marks(request.user, session):
            raise PermissionDenied("Only the assigned Session Trainer, Exam Manager, or Manager can save marks.")

        valid_statuses = {choice[0] for choice in StudentExam.Status.choices}
        updated_count = 0
        errors = []

        exams_qs = session.student_exams.select_related(
            "exam_type",
            "student_course__student",
            "student_course__course",
        )

        for ex in exams_qs:
            et = ex.exam_type or ExamType.get_for_course(ex.student_course.course)
            raw_t = (request.POST.get(f"theory_{ex.pk}") or "").strip()
            raw_p = (request.POST.get(f"practical_{ex.pk}") or "").strip()
            posted_status = request.POST.get(f"status_{ex.pk}") or ex.status
            new_status = posted_status if posted_status in valid_statuses else ex.status

            try:
                t_val = int(raw_t) if raw_t != "" else None
                p_val = int(raw_p) if raw_p != "" else None
            except ValueError:
                errors.append(f"{ex.student_course.student.name}: Marks must be whole numbers.")
                continue

            if t_val is not None and not (0 <= t_val <= et.max_theory_marks):
                errors.append(f"{ex.student_course.student.name}: Theory marks must be 0–{et.max_theory_marks}.")
                continue
            if p_val is not None and not (0 <= p_val <= et.max_practical_marks):
                errors.append(f"{ex.student_course.student.name}: Practical marks must be 0–{et.max_practical_marks}.")
                continue

            changed = (
                ex.theory_marks != t_val
                or ex.practical_marks != p_val
                or ex.status != new_status
                or ex.exam_type_id != et.pk
            )
            if changed:
                ex.exam_type = et
                ex.theory_marks = t_val
                ex.practical_marks = p_val
                ex.status = new_status
                ex.marks_entered_by = request.user
                if request.user.is_manager or request.user.is_exam_manager:
                    ex.evaluated_by = request.user
                ex.save()
                updated_count += 1

                if ex.total_marks is not None:
                    StudentActivity.objects.create(
                        student=ex.student_course.student,
                        actor=request.user,
                        event_type=StudentActivity.EventType.STATUS_CHANGED,
                        title=f"Exam Result: {ex.total_marks}/100 ({ex.grade})",
                        detail=(
                            f"{session.title} ({ex.student_course.course.code}) | "
                            f"Theory: {ex.theory_marks} + Practical: {ex.practical_marks}"
                        ),
                    )

        for err in errors:
            messages.error(request, err)
        if updated_count:
            messages.success(
                request,
                f"Saved marks/status for {updated_count} student(s). Certificates auto-queued for passed students.",
            )
        return redirect("exams:session_detail", pk=session.pk)


class StudentExamRegisterView(RoleRequiredMixin, View):
    """Trainers, Exam Managers, and Managers register completed students, assign practical topic, and collect ₹250."""
    template_name = "exams/exam_register_form.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER, RoleChoices.TRAINER]

    def get(self, request):
        initial = {}
        session_id = request.GET.get("session")
        if session_id:
            session = ExamSession.objects.filter(pk=session_id).first()
            if session:
                initial["session"] = session
                initial["exam_fee"] = Decimal("250.00")
        form = StudentExamRegistrationForm(initial=initial, user=request.user)
        return render(request, self.template_name, {"form": form})

    def post(self, request):
        form = StudentExamRegistrationForm(request.POST, user=request.user)
        if form.is_valid():
            exam = form.save(commit=False)
            exam.registered_by = request.user

            if exam.student_course.exam_fee_included:
                exam.exam_fee_status = StudentExam.FeeStatus.INCLUDED_IN_MAIN
                exam.fee_collected_by = None
                exam.fee_collected_date = None
            elif exam.exam_fee_status == StudentExam.FeeStatus.COLLECTED_BY_TRAINER:
                if not exam.fee_collected_by:
                    exam.fee_collected_by = request.user
                exam.fee_collected_date = timezone.localdate()

            exam.save()

            student = exam.student_course.student
            StudentActivity.objects.create(
                student=student,
                actor=request.user,
                event_type=StudentActivity.EventType.STATUS_CHANGED,
                title=f"Registered for Exam: {exam.session.title} ({exam.student_course.course.code})",
                detail=f"Practical: {exam.practical_topic} | Exam Fee: {exam.get_exam_fee_status_display()}",
            )
            if student.remaining_fee > 0:
                messages.warning(
                    request,
                    f"Registered {student.name}, but note: Main Course Fee Balance of ₹{student.remaining_fee} is still due.",
                )
            else:
                messages.success(request, f"Registered {student.name} into {exam.session.title}.")
            return redirect("exams:session_detail", pk=exam.session_id)

        return render(request, self.template_name, {"form": form})


class ExamManagerEvaluateView(RoleRequiredMixin, UpdateView):
    """Exam Manager & Manager review/edit individual student exam record, practical, marks, or fee."""
    model = StudentExam
    form_class = ExamManagerEvaluateForm
    template_name = "exams/exam_evaluate_form.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]

    def form_valid(self, form):
        exam = form.save(commit=False)
        exam.evaluated_by = self.request.user
        if exam.exam_fee_status == StudentExam.FeeStatus.COLLECTED_BY_TRAINER and not exam.fee_collected_by:
            exam.fee_collected_by = self.request.user
        exam.save()
        messages.success(self.request, f"Updated exam record for {exam.student_course.student.name}.")
        return redirect("exams:session_detail", pk=exam.session_id)


class StudentExamDeleteView(RoleRequiredMixin, DeleteView):
    model = StudentExam
    template_name = "exams/confirm_delete.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]

    def get_success_url(self):
        return reverse_lazy("exams:session_detail", kwargs={"pk": self.object.session_id})


class ExamTypeManageView(RoleRequiredMixin, View):
    template_name = "exams/exam_type_list.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]

    def get(self, request):
        return render(request, self.template_name, {"form": ExamTypeForm(), "exam_types": ExamType.objects.all()})

    def post(self, request):
        form = ExamTypeForm(request.POST)
        if form.is_valid():
            et = form.save()
            messages.success(request, f"Created Exam Type '{et.name}'.")
            return redirect("exams:exam_types")
        return render(request, self.template_name, {"form": form, "exam_types": ExamType.objects.all()})


class TrainerFeeSettlementView(RoleRequiredMixin, View):
    """
    Tracks ₹250 exam fees per Trainer:
    - How much taken by each trainer
    - How much handed over to Manager
    - How much pending with each trainer
    Manager can record new handovers on the same page.
    """
    template_name = "exams/fee_settlement.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER, RoleChoices.TRAINER]

    def _parse_date(self, val):
        try:
            return datetime.strptime(val, "%Y-%m-%d").date() if val else None
        except (ValueError, TypeError):
            return None

    def get(self, request):
        user = request.user
        is_plain_trainer = user.is_trainer and not (user.is_manager or user.is_exam_manager)

        trainer_id = str(user.pk) if is_plain_trainer else (request.GET.get("trainer") or "")
        start_date = self._parse_date(request.GET.get("start_date"))
        end_date = self._parse_date(request.GET.get("end_date"))

        collected_qs = StudentExam.objects.filter(
            exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER,
            fee_collected_by__isnull=False,
        ).exclude(status=StudentExam.Status.CANCELLED).select_related(
            "fee_collected_by", "student_course__student", "student_course__course", "session"
        )
        handover_qs = TrainerFeeHandover.objects.select_related("trainer", "received_by")

        if trainer_id:
            collected_qs = collected_qs.filter(fee_collected_by_id=trainer_id)
            handover_qs = handover_qs.filter(trainer_id=trainer_id)
        if start_date:
            collected_qs = collected_qs.filter(fee_collected_date__gte=start_date)
            handover_qs = handover_qs.filter(handover_date__gte=start_date)
        if end_date:
            collected_qs = collected_qs.filter(fee_collected_date__lte=end_date)
            handover_qs = handover_qs.filter(handover_date__lte=end_date)

        # Build trainer-wise summary table
        trainer_map = {}

        for ex in collected_qs:
            t = ex.fee_collected_by
            row = trainer_map.setdefault(
                t.pk,
                {
                    "trainer": t,
                    "trainer_name": t.get_full_name() or t.username,
                    "student_count": 0,
                    "taken": Decimal("0.00"),
                    "given": Decimal("0.00"),
                },
            )
            row["student_count"] += 1
            row["taken"] += ex.exam_fee or Decimal("0.00")

        for h in handover_qs:
            t = h.trainer
            row = trainer_map.setdefault(
                t.pk,
                {
                    "trainer": t,
                    "trainer_name": t.get_full_name() or t.username,
                    "student_count": 0,
                    "taken": Decimal("0.00"),
                    "given": Decimal("0.00"),
                },
            )
            row["given"] += h.amount or Decimal("0.00")

        trainer_rows = []
        total_taken = Decimal("0.00")
        total_given = Decimal("0.00")
        for row in trainer_map.values():
            row["pending"] = row["taken"] - row["given"]
            total_taken += row["taken"]
            total_given += row["given"]
            trainer_rows.append(row)

        trainer_rows.sort(key=lambda r: r["pending"], reverse=True)

        return render(
            request,
            self.template_name,
            {
                "is_plain_trainer": is_plain_trainer,
                "selected_trainer": trainer_id,
                "start_date": request.GET.get("start_date", ""),
                "end_date": request.GET.get("end_date", ""),
                "trainers": User.objects.filter(
                    groups__name__in=[RoleChoices.TRAINER, RoleChoices.EXAM_MANAGER, RoleChoices.MANAGER],
                    is_active=True,
                ).distinct().order_by("first_name", "username"),
                "trainer_rows": trainer_rows,
                "totals": {
                    "taken": total_taken,
                    "given": total_given,
                    "pending": total_taken - total_given,
                },
                "collected_entries": collected_qs.order_by("-fee_collected_date", "-created_at")[:50],
                "handovers": handover_qs[:50],
                "handover_form": TrainerFeeHandoverForm() if user.is_manager else None,
            },
        )

    def post(self, request):
        if not request.user.is_manager:
            raise PermissionDenied("Only the Manager can record Trainer-to-Manager exam fee handovers.")
        form = TrainerFeeHandoverForm(request.POST)
        if form.is_valid():
            handover = form.save(commit=False)
            handover.received_by = request.user
            handover.save()
            messages.success(
                request,
                f"Recorded ₹{handover.amount} handover from {handover.trainer.get_full_name() or handover.trainer.username}.",
            )
        else:
            messages.error(request, "Please check the handover form details and try again.")
        next_url = (request.POST.get("next") or "").strip()
        if next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect("exams:fee_settlement")