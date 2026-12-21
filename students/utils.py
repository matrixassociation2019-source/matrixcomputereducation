from django.db.models import Q

from accounts.models import RoleChoices, User
from attendance.models import StaffShift
from employees.models import Employee

FACULTY_ROLES = [
    RoleChoices.TRAINER,
]


def get_course_assigned_trainer_ids(course_id):
    """
    Returns a list of active trainer User IDs assigned to teach `course_id`
    via Employee.teaching_courses. Returns [] if none are mapped yet.
    """
    if not str(course_id or "").isdigit():
        return []
    return list(
        Employee.objects.filter(
            user__is_active=True,
            user__groups__name__in=FACULTY_ROLES,
            teaching_courses__pk=int(course_id),
        )
        .values_list("user_id", flat=True)
        .distinct()
    )


def get_matching_shifts_for_batch(batch, center_id=None, course_id=None):
    """
    Returns active StaffShift records (for active faculty) whose shift window
    fully covers `batch.start_time` to `batch.end_time`, matches the center
    (or covers All Centers where shift.center is NULL), and—when `course_id`
    is provided and has trainers mapped in Staff HR—teaches that course.
    """
    if not batch or not getattr(batch, "start_time", None) or not getattr(batch, "end_time", None):
        return StaffShift.objects.none()

    raw_center = center_id or getattr(batch, "center_id", None)
    clean_center_id = int(raw_center) if str(raw_center or "").isdigit() else None

    shifts_qs = (
        StaffShift.objects.filter(
            is_active=True,
            staff__is_active=True,
            staff__groups__name__in=FACULTY_ROLES,
            start_time__lte=batch.start_time,
            end_time__gte=batch.end_time,
        )
        .select_related("staff", "center")
        .distinct()
        .order_by("staff__first_name", "staff__username", "start_time")
    )

    if clean_center_id:
        shifts_qs = shifts_qs.filter(Q(center__isnull=True) | Q(center_id=clean_center_id))

    if str(course_id or "").isdigit():
        mapped_trainer_ids = get_course_assigned_trainer_ids(course_id)
        if mapped_trainer_ids:
            shifts_qs = shifts_qs.filter(staff_id__in=mapped_trainer_ids)

    return shifts_qs


def get_available_trainers_for_batch(batch, center_id=None, course_id=None):
    """
    Returns a User queryset of active trainers/faculty available for the given
    batch, center, and (optionally) course.
    """
    shifts_qs = get_matching_shifts_for_batch(batch, center_id=center_id, course_id=course_id)
    staff_ids = shifts_qs.values_list("staff_id", flat=True).distinct()
    return User.objects.filter(pk__in=staff_ids).order_by("first_name", "username")