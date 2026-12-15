from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from .models import RoleChoices


class RoleRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """
    Allows access if the user has ANY of the allowed_roles OR is a Manager.
    Usage:
        class ExamMarksView(RoleRequiredMixin, UpdateView):
            allowed_roles = [RoleChoices.EXAM_MANAGER]
    """
    allowed_roles: list[str] = []

    def test_func(self):
        user = self.request.user
        if user.is_manager:
            return True
        return any(user.has_role(role) for role in self.allowed_roles)


class ManagerOnlyDeleteMixin(LoginRequiredMixin, UserPassesTestMixin):
    """
    Rule 3(iv): Strictly blocks all non-managers from deleting any MIS record.
    """
    def test_func(self):
        return self.request.user.is_manager

    def handle_no_permission(self):
        raise PermissionDenied("Only a Manager can delete records from the MIS.")


class OwnRecordsQuerysetMixin(LoginRequiredMixin):
    """
    Rule 2(i): Enforces strict own-record isolation.
    Managers bypass filtering. Other roles only see records owned by/assigned to them.

    Configure `owner_lookup_map` on your View:
        owner_lookup_map = {
            RoleChoices.COUNSELLOR: "assigned_counsellor__user",
            RoleChoices.TELECALLER: "created_by",
            RoleChoices.TRAINER: "trainer__user",
        }
    """
    owner_lookup_map: dict[str, str] = {}
    bypass_roles: list[str] = [RoleChoices.MANAGER]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user

        # Managers (and any view-specific full-access roles like BatchManager on Batch views) see all
        if user.is_superuser or any(user.has_role(r) for r in self.bypass_roles):
            return qs

        # Combine filters with OR if a single user holds multiple roles (e.g., TeleCaller + Counsellor)
        combined_filter = Q()
        matched_any_role = False

        for role_name, field_lookup in self.owner_lookup_map.items():
            if user.has_role(role_name):
                combined_filter |= Q(**{field_lookup: user})
                matched_any_role = True

        if not matched_any_role:
            return qs.none()

        return qs.filter(combined_filter).distinct()