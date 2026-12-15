from decimal import Decimal
from django.contrib import messages
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import DeleteView, DetailView, ListView, UpdateView
from accounts.mixins import RoleRequiredMixin
from accounts.models import RoleChoices, User
from students.models import StudentActivity
from .forms import (
    CertificateStatusForm,
    ExamManagerEvaluationForm,
    ExamTypeForm,
    StudentExamRegistrationForm,
    TrainerTheoryMarksForm,
)
from .models import Certificate, ExamType, StudentExam


class ExamListView(RoleRequiredMixin, ListView):
    """
    Central Exam Register & Exam Fee Collection Ledger.
    - Manager & Exam Manager: see all exams + ₹250 exam fee collection totals.
    - Trainer: sees only their own assigned students' exams to enter Theory marks (30).
    """
    model = StudentExam
    template_name = "exams/exam_list.html"
    context_object_name = "exams"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER, RoleChoices.TRAINER]

    def get_queryset(self):
        qs = (
            StudentExam.objects.select_related(
                "student_course__student",
                "student_course__course",
                "student_course__center",
                "student_course__trainer",
                "exam_type",
                "certificate",
            )
        )
        user = self.request.user
        if user.is_trainer and not (user.is_manager or user.is_exam_manager):
            qs = qs.filter(student_course__trainer=user)

        status = self.request.GET.get("status") or ""
        fee_status = self.request.GET.get("fee_status") or ""
        exam_type = self.request.GET.get("exam_type") or ""
        trainer_id = self.request.GET.get("trainer") or ""
        q = (self.request.GET.get("q") or "").strip()

        if status:
            qs = qs.filter(status=status)
        if fee_status:
            qs = qs.filter(exam_fee_status=fee_status)
        if exam_type:
            qs = qs.filter(exam_type_id=exam_type)
        if trainer_id:
            qs = qs.filter(student_course__trainer_id=trainer_id)
        if q:
            qs = qs.filter(
                Q(student_course__student__name__icontains=q)
                | Q(student_course__student__mobile_no__icontains=q)
                | Q(student_course__course__code__icontains=q)
            )
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["exam_types"] = ExamType.objects.filter(is_active=True)
        context["trainers"] = User.objects.filter(
            groups__name=RoleChoices.TRAINER, is_active=True
        ).distinct().order_by("username")
        context["filters"] = {
            "status": self.request.GET.get("status", ""),
            "fee_status": self.request.GET.get("fee_status", ""),
            "exam_type": self.request.GET.get("exam_type", ""),
            "trainer": self.request.GET.get("trainer", ""),
            "q": self.request.GET.get("q", ""),
        }

        if self.request.user.is_manager or self.request.user.is_exam_manager:
            all_exams = StudentExam.objects.exclude(status=StudentExam.Status.CANCELLED)
            context["fee_summary"] = {
                "collected_separately": all_exams.filter(
                    exam_fee_status=StudentExam.FeeStatus.PAID_SEPARATELY
                ).aggregate(total=Sum("exam_fee"))["total"] or Decimal("0.00"),
                "pending_amount": all_exams.filter(
                    exam_fee_status=StudentExam.FeeStatus.PENDING
                ).aggregate(total=Sum("exam_fee"))["total"] or Decimal("0.00"),
                "included_count": all_exams.filter(
                    exam_fee_status=StudentExam.FeeStatus.INCLUDED_IN_MAIN
                ).count(),
            }
        return context


class ExamTypeManageView(RoleRequiredMixin, View):
    template_name = "exams/exam_type_list.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]

    def get(self, request):
        return render(
            request,
            self.template_name,
            {"form": ExamTypeForm(), "exam_types": ExamType.objects.all()},
        )

    def post(self, request):
        form = ExamTypeForm(request.POST)
        if form.is_valid():
            et = form.save()
            messages.success(request, f"Created Exam Type '{et.name}'.")
            return redirect("exams:exam_types")
        return render(
            request,
            self.template_name,
            {"form": form, "exam_types": ExamType.objects.all()},
        )


class StudentExamRegisterView(RoleRequiredMixin, View):
    """Registers an eligible student (completion_date filled) for an exam."""
    template_name = "exams/exam_register_form.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]

    def get(self, request):
        form = StudentExamRegistrationForm()
        return render(request, self.template_name, {"form": form})

    def post(self, request):
        form = StudentExamRegistrationForm(request.POST)
        if form.is_valid():
            exam = form.save(commit=False)
            exam.registered_by = request.user
            if exam.exam_fee_status == StudentExam.FeeStatus.PAID_SEPARATELY:
                exam.exam_fee_collected_by = request.user
                exam.exam_fee_paid_date = timezone.localdate()
            exam.save()

            student = exam.student_course.student
            StudentActivity.objects.create(
                student=student,
                actor=request.user,
                event_type=StudentActivity.EventType.STATUS_CHANGED,
                title=f"Registered for {exam.exam_type.name} ({exam.student_course.course.code})",
                detail=f"Exam Fee: ₹{exam.exam_fee} ({exam.get_exam_fee_status_display()})",
            )
            if student.remaining_fee > 0:
                messages.warning(
                    request,
                    f"Registered {student.name}, but note: Main Course Fee Balance of ₹{student.remaining_fee} is still due.",
                )
            else:
                messages.success(request, f"Registered {student.name} for {exam.exam_type.name}.")
            return redirect("exams:exam_list")
        return render(request, self.template_name, {"form": form})


class TrainerTheoryMarksView(RoleRequiredMixin, UpdateView):
    """Allows Trainers to enter Theory Marks (out of 30) for their own students."""
    model = StudentExam
    form_class = TrainerTheoryMarksForm
    template_name = "exams/exam_theory_form.html"
    allowed_roles = [RoleChoices.TRAINER, RoleChoices.EXAM_MANAGER, RoleChoices.MANAGER]

    def get_queryset(self):
        qs = super().get_queryset().select_related("student_course__student", "student_course__course", "exam_type")
        user = self.request.user
        if user.is_trainer and not (user.is_manager or user.is_exam_manager):
            return qs.filter(student_course__trainer=user)
        return qs

    def form_valid(self, form):
        exam = form.save(commit=False)
        exam.theory_entered_by = self.request.user
        exam.save()
        messages.success(
            self.request,
            f"Saved Theory marks ({exam.theory_marks}/{exam.exam_type.max_theory_marks}) for {exam.student_course.student.name}.",
        )
        return redirect("exams:exam_list")


class ExamManagerEvaluateView(RoleRequiredMixin, UpdateView):
    """Exam Manager & Manager review/edit Theory marks, set Practical marks (70), and collect ₹250 exam fee."""
    model = StudentExam
    form_class = ExamManagerEvaluationForm
    template_name = "exams/exam_evaluate_form.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]

    def form_valid(self, form):
        exam = form.save(commit=False)
        exam.evaluated_by = self.request.user
        if exam.exam_fee_status == StudentExam.FeeStatus.PAID_SEPARATELY and not exam.exam_fee_collected_by:
            exam.exam_fee_collected_by = self.request.user
        exam.save()

        if exam.total_marks is not None:
            StudentActivity.objects.create(
                student=exam.student_course.student,
                actor=self.request.user,
                event_type=StudentActivity.EventType.STATUS_CHANGED,
                title=f"Exam Result: {exam.total_marks}/100 ({exam.grade})",
                detail=(
                    f"{exam.exam_type.name} - {exam.student_course.course.code} | "
                    f"Theory: {exam.theory_marks} + Practical: {exam.practical_marks}"
                ),
            )
        messages.success(self.request, f"Updated exam evaluation for {exam.student_course.student.name}.")
        return redirect("exams:exam_list")


class StudentExamDeleteView(RoleRequiredMixin, DeleteView):
    """Exam Manager and Manager can delete exam records."""
    model = StudentExam
    template_name = "exams/confirm_delete.html"
    success_url = reverse_lazy("exams:exam_list")
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]


class GenerateCertificateView(RoleRequiredMixin, View):
    """1-click certificate creation for passed, certificate-eligible exams."""
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]

    def post(self, request, pk):
        exam = get_object_or_404(StudentExam, pk=pk)
        if not exam.can_generate_certificate:
            messages.error(request, "Certificate can only be generated once for a passed certificate-eligible exam.")
            return redirect("exams:exam_list")

        cert = Certificate.objects.create(student_exam=exam, issued_by=request.user)
        StudentActivity.objects.create(
            student=exam.student_course.student,
            actor=request.user,
            event_type=StudentActivity.EventType.STATUS_CHANGED,
            title=f"Certificate Generated: {cert.certificate_no}",
            detail=f"Course: {exam.student_course.course.name} | Grade: {exam.grade} ({exam.total_marks}/100)",
        )
        messages.success(request, f"Certificate {cert.certificate_no} generated for {exam.student_course.student.name}.")
        return redirect("exams:certificate_list")


class CertificateListView(RoleRequiredMixin, ListView):
    model = Certificate
    template_name = "exams/certificate_list.html"
    context_object_name = "certificates"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]

    def get_queryset(self):
        return Certificate.objects.select_related(
            "student_exam__student_course__student",
            "student_exam__student_course__course",
            "issued_by",
        )


class CertificatePrintView(RoleRequiredMixin, DetailView):
    model = Certificate
    template_name = "exams/certificate_print.html"
    context_object_name = "certificate"
    allowed_roles = [
        RoleChoices.MANAGER,
        RoleChoices.EXAM_MANAGER,
        RoleChoices.BATCH_MANAGER,
        RoleChoices.COUNSELLOR,
        RoleChoices.TRAINER,
    ]

    def get_queryset(self):
        qs = Certificate.objects.select_related(
            "student_exam__student_course__student",
            "student_exam__student_course__course",
            "student_exam__exam_type",
        )
        user = self.request.user
        if user.is_manager or user.is_exam_manager or user.is_batch_manager:
            return qs

        filters = Q()
        if user.is_counsellor:
            filters |= Q(student_exam__student_course__student__counsellor=user)
        if user.is_trainer:
            filters |= Q(student_exam__student_course__trainer=user)
        return qs.filter(filters).distinct()


class CertificateHandoverUpdateView(RoleRequiredMixin, UpdateView):
    model = Certificate
    form_class = CertificateStatusForm
    template_name = "exams/exam_theory_form.html"
    success_url = reverse_lazy("exams:certificate_list")
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER]
