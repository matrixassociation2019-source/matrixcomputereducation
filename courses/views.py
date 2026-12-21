from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count
from django.urls import reverse_lazy
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from accounts.mixins import ManagerOnlyDeleteMixin, RoleRequiredMixin
from accounts.models import RoleChoices
from centers.models import BatchCategory
from employees.models import Employee
from students.models import StudentCourse

from .forms import CourseForm
from .models import Course


class CourseListView(LoginRequiredMixin, ListView):
    model = Course
    template_name = "courses/course_list.html"
    context_object_name = "courses"

    def get_queryset(self):
        return Course.objects.select_related("category")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["categories"] = BatchCategory.objects.filter(is_active=True)
        return context


class CourseDetailView(LoginRequiredMixin, DetailView):
    model = Course
    template_name = "courses/course_detail.html"
    context_object_name = "course"

    def get_queryset(self):
        return Course.objects.select_related("category")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        course = self.object

        # Active student counts per trainer for this course
        active_counts = dict(
            StudentCourse.objects.filter(
                course=course,
                status="ACTIVE",
                student__status="ACTIVE",
                trainer__isnull=False,
            )
            .values("trainer_id")
            .annotate(cnt=Count("id"))
            .values_list("trainer_id", "cnt")
        )

        # 1. Trainers explicitly assigned to teach this course on their Employee profile
        assigned_emps = list(
            course.assigned_trainers.filter(
                user__is_active=True,
                user__groups__name=RoleChoices.TRAINER,
            )
            .select_related("user", "primary_center")
            .distinct()
            .order_by("user__first_name", "user__username")
        )

        trainers = []
        seen_user_ids = set()
        for emp in assigned_emps:
            seen_user_ids.add(emp.user_id)
            trainers.append({
                "emp": emp,
                "user": emp.user,
                "name": emp.full_name,
                "center": emp.primary_center.name if emp.primary_center else "All Centers",
                "active_students": active_counts.get(emp.user_id, 0),
                "is_assigned": True,
            })

        # 2. Fallback: Trainers currently teaching active students in this course (if not yet ticked in Employee Edit)
        extra_user_ids = [uid for uid in active_counts if uid not in seen_user_ids]
        if extra_user_ids:
            extra_emps = {
                e.user_id: e
                for e in Employee.objects.filter(user_id__in=extra_user_ids).select_related("user", "primary_center")
            }
            for sc in StudentCourse.objects.filter(
                course=course,
                status="ACTIVE",
                student__status="ACTIVE",
                trainer_id__in=extra_user_ids,
            ).select_related("trainer"):
                uid = sc.trainer_id
                if uid in seen_user_ids:
                    continue
                seen_user_ids.add(uid)
                emp = extra_emps.get(uid)
                trainers.append({
                    "emp": emp,
                    "user": sc.trainer,
                    "name": emp.full_name if emp else (sc.trainer.get_full_name() or sc.trainer.username),
                    "center": emp.primary_center.name if (emp and emp.primary_center) else "All Centers",
                    "active_students": active_counts.get(uid, 0),
                    "is_assigned": False,
                })

        context["course_trainers"] = trainers
        return context


class CourseCreateView(RoleRequiredMixin, CreateView):
    model = Course
    form_class = CourseForm
    template_name = "courses/course_form.html"
    success_url = reverse_lazy("courses:course_list")
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COURSE_MANAGER]


class CourseUpdateView(RoleRequiredMixin, UpdateView):
    model = Course
    form_class = CourseForm
    template_name = "courses/course_form.html"
    success_url = reverse_lazy("courses:course_list")
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.COURSE_MANAGER]


class CourseDeleteView(ManagerOnlyDeleteMixin, DeleteView):
    model = Course
    template_name = "courses/confirm_delete.html"
    success_url = reverse_lazy("courses:course_list")