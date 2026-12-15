from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Q, Sum
from django.shortcuts import render
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from accounts.mixins import ManagerOnlyDeleteMixin, RoleRequiredMixin
from accounts.models import RoleChoices, User
from attendance.models import StaffShift
from students.models import StudentCourse

from .forms import BatchCategoryForm, BatchForm, CenterCapacityForm, CenterForm
from .models import Batch, BatchCategory, Center, CenterCapacity


# --- CENTERS ---
class CenterListView(LoginRequiredMixin, ListView):
    model = Center
    template_name = "centers/center_list.html"
    context_object_name = "centers"

    def get_queryset(self):
        qs = Center.objects.prefetch_related("capacities__category", "present_counsellors")
        user = self.request.user
        if user.is_manager or user.is_batch_manager:
            return qs
        return qs.filter(staff_profiles__user=user).distinct()


class CenterDetailView(LoginRequiredMixin, DetailView):
    model = Center
    template_name = "centers/center_detail.html"
    context_object_name = "center"

    def get_queryset(self):
        qs = Center.objects.prefetch_related("capacities__category", "present_counsellors", "batches__category")
        user = self.request.user
        if user.is_manager or user.is_batch_manager:
            return qs
        return qs.filter(staff_profiles__user=user).distinct()


class CenterCreateView(RoleRequiredMixin, CreateView):
    model = Center
    form_class = CenterForm
    template_name = "centers/center_form.html"
    success_url = reverse_lazy("centers:center_list")
    allowed_roles = [RoleChoices.MANAGER]


class CenterUpdateView(RoleRequiredMixin, UpdateView):
    model = Center
    form_class = CenterForm
    template_name = "centers/center_form.html"
    success_url = reverse_lazy("centers:center_list")
    allowed_roles = [RoleChoices.MANAGER]


class CenterDeleteView(ManagerOnlyDeleteMixin, DeleteView):
    model = Center
    template_name = "centers/confirm_delete.html"
    success_url = reverse_lazy("centers:center_list")


# --- CENTER CAPACITY (PCs / SEATS) ---
class CenterCapacityCreateView(RoleRequiredMixin, CreateView):
    model = CenterCapacity
    form_class = CenterCapacityForm
    template_name = "centers/capacity_form.html"
    success_url = reverse_lazy("centers:center_list")
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER]


class CenterCapacityUpdateView(RoleRequiredMixin, UpdateView):
    model = CenterCapacity
    form_class = CenterCapacityForm
    template_name = "centers/capacity_form.html"
    success_url = reverse_lazy("centers:center_list")
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER]


# --- BATCH CATEGORIES ---
class BatchCategoryListView(RoleRequiredMixin, ListView):
    model = BatchCategory
    template_name = "centers/category_list.html"
    context_object_name = "categories"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.COURSE_MANAGER]


class BatchCategoryCreateView(RoleRequiredMixin, CreateView):
    model = BatchCategory
    form_class = BatchCategoryForm
    template_name = "centers/category_form.html"
    success_url = reverse_lazy("centers:category_list")
    allowed_roles = [RoleChoices.MANAGER]


# --- BATCHES (GLOBAL + CENTER-SPECIFIC) ---
class BatchListView(LoginRequiredMixin, ListView):
    model = Batch
    template_name = "centers/batch_list.html"
    context_object_name = "batches"

    def get_queryset(self):
        qs = Batch.objects.select_related("center", "category")
        user = self.request.user
        if user.is_manager or user.is_batch_manager:
            return qs
        # Staff see global batches + batches belonging to their assigned centers
        return qs.filter(
            Q(center__isnull=True) | Q(center__staff_profiles__user=user)
        ).distinct()


class BatchCreateView(RoleRequiredMixin, CreateView):
    model = Batch
    form_class = BatchForm
    template_name = "centers/batch_form.html"
    success_url = reverse_lazy("centers:batch_list")
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER]


class BatchUpdateView(RoleRequiredMixin, UpdateView):
    model = Batch
    form_class = BatchForm
    template_name = "centers/batch_form.html"
    success_url = reverse_lazy("centers:batch_list")
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER]


class BatchDeleteView(ManagerOnlyDeleteMixin, DeleteView):
    model = Batch
    template_name = "centers/confirm_delete.html"
    success_url = reverse_lazy("centers:batch_list")


# --- BATCH & TRAINER OCCUPANCY GRID ---
def _get_category_capacities(centers_qs, category_id=""):
    """
    Returns:
      - breakdown: list of {"id": ..., "name": ..., "usable": ...} per active BatchCategory
      - active_limit: usable PC/seat capacity (total_units - repair_units) for the selected stream
    """
    categories = BatchCategory.objects.filter(is_active=True).order_by("name")
    breakdown = []
    active_limit = 0

    for cat in categories:
        usable = 0
        for center in centers_qs:
            if hasattr(center, "capacities"):
                agg = center.capacities.filter(category=cat).aggregate(
                    units=Sum("total_units"),
                    repairs=Sum("repair_units"),
                )
                usable += max((agg["units"] or 0) - (agg["repairs"] or 0), 0)

        breakdown.append({"id": cat.pk, "name": cat.name, "usable": usable})
        if not category_id or str(cat.pk) == str(category_id):
            active_limit += usable

    return breakdown, active_limit


class OccupancyGridView(RoleRequiredMixin, View):
    """
    Batch x Trainer Occupancy Grid for Managers, Batch Managers, and Counsellors.
    Color-codes batch load against the selected Center and Stream's usable capacity.
    """
    template_name = "centers/occupancy_grid.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.COUNSELLOR]

    def get(self, request):
        center_id = request.GET.get("center") or ""
        category_id = request.GET.get("category") or ""

        centers = Center.objects.filter(is_active=True).order_by("name")
        categories = BatchCategory.objects.filter(is_active=True).order_by("name")

        if center_id:
            selected_centers = centers.filter(pk=center_id)
            batches = Batch.objects.filter(is_active=True).filter(
                Q(center_id=center_id) | Q(center__isnull=True)
            ).order_by("start_time")
        else:
            selected_centers = centers
            batches = Batch.objects.filter(is_active=True).order_by("start_time")

        category_capacities, capacity_limit = _get_category_capacities(selected_centers, category_id)

        trainers = (
            User.objects.filter(groups__name=RoleChoices.TRAINER, is_active=True)
            .distinct()
            .order_by("first_name", "username")
        )

        enrollments = StudentCourse.objects.filter(
            status=StudentCourse.Status.ACTIVE,
            student__status="ACTIVE",
        ).select_related("student", "course", "course__category", "center", "batch", "trainer")

        if center_id:
            enrollments = enrollments.filter(center_id=center_id)
        if category_id:
            enrollments = enrollments.filter(course__category_id=category_id)

        cell_students = {}
        batch_totals = {}
        for sc in enrollments:
            t_key = str(sc.trainer_id) if sc.trainer_id else "unassigned"
            cell_key = f"{sc.batch_id}_{t_key}"
            cell_students.setdefault(cell_key, []).append({
                "name": sc.student.name,
                "short_id": sc.student.short_id,
                "mobile": sc.student.mobile_no,
                "course": sc.course.code,
                "center": sc.center.name,
                "url": reverse("students:student_detail", args=[sc.student.pk]),
            })
            batch_totals[sc.batch_id] = batch_totals.get(sc.batch_id, 0) + 1

        grid_rows = []
        for batch in batches:
            row_total = batch_totals.get(batch.pk, 0)

            if row_total == 0:
                status_color = "empty"
            elif capacity_limit > 0:
                ratio = row_total / capacity_limit
                if ratio >= 1.0:
                    status_color = "red"
                elif ratio >= 0.75:
                    status_color = "amber"
                else:
                    status_color = "green"
            else:
                status_color = "green"

            cells = []
            for trainer in trainers:
                key = f"{batch.pk}_{trainer.pk}"
                cells.append({
                    "key": key,
                    "trainer_name": trainer.get_full_name() or trainer.username,
                    "count": len(cell_students.get(key, [])),
                })

            unassigned_key = f"{batch.pk}_unassigned"
            grid_rows.append({
                "batch": batch,
                "cells": cells,
                "unassigned_key": unassigned_key,
                "unassigned_count": len(cell_students.get(unassigned_key, [])),
                "row_total": row_total,
                "status_color": status_color,
            })

        return render(
            request,
            self.template_name,
            {
                "centers": centers,
                "categories": categories,
                "selected_center": center_id,
                "selected_category": category_id,
                "category_capacities": category_capacities,
                "capacity_limit": capacity_limit,
                "trainers": trainers,
                "grid_rows": grid_rows,
                "cell_students_json": cell_students,
            },
        )


# --- TRAINER AVAILABILITY & SHIFT-AWARE SCHEDULE ---
class TrainerAvailabilityView(RoleRequiredMixin, View):
    """
    Batch x Center Trainer Availability Grid for Managers, Batch Managers, and Counsellors.
    - Supports multiple trainers in the same batch at the same center.
    - Highlights empty batches where no trainer is assigned.
    - Lists free/available trainers strictly based on their configured StaffShift timings.
    """
    template_name = "centers/trainer_availability.html"
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.COUNSELLOR]

    def get(self, request):
        center_id = request.GET.get("center") or ""
        trainer_id = request.GET.get("trainer") or ""

        all_centers = Center.objects.filter(is_active=True).order_by("name")
        display_centers = all_centers.filter(pk=center_id) if center_id else all_centers

        all_trainers = (
            User.objects.filter(groups__name=RoleChoices.TRAINER, is_active=True)
            .distinct()
            .order_by("first_name", "username")
        )
        batches = Batch.objects.filter(is_active=True).order_by("start_time")

        enrollments = StudentCourse.objects.filter(
            status=StudentCourse.Status.ACTIVE,
            student__status="ACTIVE",
            trainer__isnull=False,
        ).select_related("trainer", "center", "batch", "course")

        if center_id:
            enrollments = enrollments.filter(center_id=center_id)
        if trainer_id:
            enrollments = enrollments.filter(trainer_id=trainer_id)

        # Group active trainers by (batch_id, center_id)
        slot_map = {}
        busy_by_batch = {}

        for sc in enrollments:
            slot_key = (sc.batch_id, sc.center_id)
            t_bucket = slot_map.setdefault(slot_key, {})
            if sc.trainer_id not in t_bucket:
                t_bucket[sc.trainer_id] = {
                    "id": sc.trainer_id,
                    "name": sc.trainer.get_full_name() or sc.trainer.username,
                    "count": 0,
                    "courses": set(),
                }
            t_bucket[sc.trainer_id]["count"] += 1
            t_bucket[sc.trainer_id]["courses"].add(sc.course.code)
            busy_by_batch.setdefault(sc.batch_id, set()).add(sc.trainer_id)

        # Map active duty shifts per trainer
        shifts_by_trainer = {}
        for sh in StaffShift.objects.filter(staff__in=all_trainers, is_active=True):
            shifts_by_trainer.setdefault(sh.staff_id, []).append(sh)

        grid_rows = []
        for batch in batches:
            center_cells = []
            batch_has_any_trainer = False

            for center in display_centers:
                t_dict = slot_map.get((batch.pk, center.pk), {})
                trainer_list = []
                for info in sorted(t_dict.values(), key=lambda x: x["name"].lower()):
                    trainer_list.append({
                        "id": info["id"],
                        "name": info["name"],
                        "count": info["count"],
                        "courses": ", ".join(sorted(info["courses"])),
                    })
                if trainer_list:
                    batch_has_any_trainer = True
                center_cells.append({
                    "center": center,
                    "trainers": trainer_list,
                })

            # Only show trainers as Free if they are not busy AND have an active shift covering this batch
            busy_ids = busy_by_batch.get(batch.pk, set())
            free_trainers = []
            for t in all_trainers:
                if t.pk in busy_ids:
                    continue
                t_shifts = shifts_by_trainer.get(t.pk, [])
                if any(sh.covers_batch(batch, center_id=center_id or None) for sh in t_shifts):
                    free_trainers.append(t.get_full_name() or t.username)

            grid_rows.append({
                "batch": batch,
                "cells": center_cells,
                "is_empty_batch": not batch_has_any_trainer,
                "free_trainers": free_trainers,
            })

        return render(
            request,
            self.template_name,
            {
                "all_centers": all_centers,
                "display_centers": display_centers,
                "all_trainers": all_trainers,
                "selected_center": center_id,
                "selected_trainer": trainer_id,
                "grid_rows": grid_rows,
            },
        )