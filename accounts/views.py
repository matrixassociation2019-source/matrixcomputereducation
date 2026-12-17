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
from django.db.models import Q, Sum
from exams.models import StudentExam, TrainerFeeHandover
from certificates.models import Certificate
from students.models import CourseExtensionRequest, StudentCourse,InstallmentSchedule
from attendance.models import Attendance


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

