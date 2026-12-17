from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.utils import timezone
from .forms import OTPRequestForm, OTPVerifyResetForm, UsernameLoginForm
from .models import PasswordResetOTP, User
from .services import dispatch_password_reset_otp
from accounts.models import RoleChoices
from attendance.models import Attendance, StaffTimeLog
from attendance.views import format_minutes
from centers.models import Center
from datetime import timedelta
from decimal import Decimal
from django.db.models import Sum
from exams.models import StudentExam, TrainerFeeHandover
from certificates.models import Certificate
from students.models import CourseExtensionRequest, StudentCourse,InstallmentSchedule


class LoginView(View):
    template_name = "accounts/login.html"

    def get(self, request):
        if request.user.is_authenticated:
            return redirect("dashboard")
        return render(request, self.template_name, {"form": UsernameLoginForm()})

    def post(self, request):
        form = UsernameLoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            return redirect(request.GET.get("next") or "dashboard")
        return render(request, self.template_name, {"form": form})


class LogoutView(View):
    def post(self, request):
        logout(request)
        messages.info(request, "You have been logged out.")
        return redirect("accounts:login")


class PasswordResetRequestView(View):
    template_name = "accounts/password_reset_request.html"

    def get(self, request):
        return render(request, self.template_name, {"form": OTPRequestForm()})

    def post(self, request):
        form = OTPRequestForm(request.POST)
        if form.is_valid():
            username = form.cleaned_data["username"].strip()
            user = User.objects.filter(username=username, is_active=True).first()
            if user:
                dispatch_password_reset_otp(user)
                request.session["reset_user_id"] = user.id
            # Generic message prevents username enumeration
            messages.success(
                request,
                "If that username exists, a 6-digit OTP has been sent to your registered Email and WhatsApp.",
            )
            return redirect("accounts:password_reset_verify")
        return render(request, self.template_name, {"form": form})


class PasswordResetVerifyView(View):
    template_name = "accounts/password_reset_verify.html"

    def get(self, request):
        if not request.session.get("reset_user_id"):
            return redirect("accounts:password_reset_request")
        return render(request, self.template_name, {"form": OTPVerifyResetForm()})

    def post(self, request):
        user_id = request.session.get("reset_user_id")
        if not user_id:
            return redirect("accounts:password_reset_request")

        user = get_object_or_404(User, id=user_id, is_active=True)
        form = OTPVerifyResetForm(request.POST)

        if form.is_valid():
            latest_otp = PasswordResetOTP.objects.filter(user=user, is_used=False).first()
            if not latest_otp:
                messages.error(request, "No active OTP found. Please request a new one.")
                return redirect("accounts:password_reset_request")

            is_valid, msg = latest_otp.verify(form.cleaned_data["otp"])
            if is_valid:
                user.set_password(form.cleaned_data["new_password"])
                user.save(update_fields=["password"])
                request.session.pop("reset_user_id", None)
                messages.success(request, "Password updated successfully. Please log in.")
                return redirect("accounts:login")

            form.add_error("otp", msg)

        return render(request, self.template_name, {"form": form})

class DashboardView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        my_logs = list(StaffTimeLog.objects.filter(staff=self.request.user, date=today).order_by("in_time"))
        open_punch = next((l for l in reversed(my_logs) if l.in_time and not l.out_time), None)
        total_mins = sum(l.duration_minutes for l in my_logs)

        context["my_punch"] = {
            "open_session": open_punch,
            "sessions": my_logs,
            "total_display": format_minutes(total_mins),
            "centers": Center.objects.filter(is_active=True),
        }
        if self.request.user.is_manager or self.request.user.is_exam_manager:
            today = timezone.localdate()
            week_start = today - timedelta(days=today.weekday())
            completed_qs = StudentExam.objects.filter(status=StudentExam.Status.COMPLETED)
            taken_total = StudentExam.objects.filter(
                exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER
            ).exclude(status=StudentExam.Status.CANCELLED).aggregate(total=Sum("exam_fee"))["total"] or Decimal("0.00")
            given_total = TrainerFeeHandover.objects.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

            context["exam_stats"] = {
                "given_week": completed_qs.filter(session__exam_date__gte=week_start,
                                                  session__exam_date__lte=today).count(),
                "given_month": completed_qs.filter(session__exam_date__year=today.year,
                                                   session__exam_date__month=today.month).count(),
                "given_year": completed_qs.filter(session__exam_date__year=today.year).count(),
                "pending_count": StudentExam.objects.filter(status=StudentExam.Status.REGISTERED).count(),
                "fee_collected": given_total,
                "fee_pending": taken_total - given_total,
                "certs_remaining": Certificate.objects.exclude(status=Certificate.Status.GIVEN).count(),
            }
        if self.request.user.is_manager:
            today = timezone.localdate()
            overdue_qs = InstallmentSchedule.objects.exclude(
                status__in=["PAID", "CANCELLED"]
            ).filter(student__status="ACTIVE", due_date__lt=today)
            context["finance_alerts"] = {
                "overdue_count": overdue_qs.count(),
                "overdue_amount": overdue_qs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00"),
            }
        if self.request.user.is_manager:
            today = timezone.localdate()
            today_qs = Attendance.objects.filter(date=today)
            # Trainers who have active assigned students but haven't marked any attendance today
            active_trainer_ids = StudentCourse.objects.filter(
                status=StudentCourse.Status.ACTIVE, trainer__isnull=False
            ).values_list("trainer_id", flat=True).distinct()
            marked_trainer_ids = today_qs.values_list("marked_by_id", flat=True).distinct()
            unmarked_trainers = User.objects.filter(pk__in=active_trainer_ids).exclude(pk__in=marked_trainer_ids)

            context["att_today"] = {
                "total_marked": today_qs.count(),
                "present": today_qs.filter(status=Attendance.Status.PRESENT).count(),
                "absent": today_qs.filter(status=Attendance.Status.ABSENT).count(),
                "late": today_qs.filter(status=Attendance.Status.LATE).count(),
                "holiday_leave": today_qs.filter(status__in=[Attendance.Status.HOLIDAY, Attendance.Status.LEAVE]).count(),
                "unmarked_trainers": unmarked_trainers,
            }
        if self.request.user.is_manager or self.request.user.is_course_manager or self.request.user.is_batch_manager:
            today = timezone.localdate()
            context["course_alerts"] = {
                "pending_start": StudentCourse.objects.filter(status=StudentCourse.Status.PENDING).count(),
                "on_hold": StudentCourse.objects.filter(status=StudentCourse.Status.ON_HOLD).count(),
                "overdue": StudentCourse.objects.filter(
                    status=StudentCourse.Status.ACTIVE,
                    expected_end_date__lt=today,
                    completion_date__isnull=True,
                ).count(),
                "ext_requests": CourseExtensionRequest.objects.filter(
                    status=CourseExtensionRequest.Status.PENDING
                ).count(),
            }
        return context

