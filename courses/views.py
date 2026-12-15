from django.contrib.auth.mixins import LoginRequiredMixin
from django.urls import reverse_lazy
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView
from accounts.mixins import ManagerOnlyDeleteMixin, RoleRequiredMixin
from accounts.models import RoleChoices
from centers.models import BatchCategory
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