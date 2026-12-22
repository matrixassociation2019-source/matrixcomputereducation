from accounts.models import FeeChangeRequest
from students.models import BatchTransferRequest, CourseExtensionRequest


def manager_pending_approvals(request):
    """
    Provides live pending approval counts for navbar badges.
    Runs 0 DB queries for non-Manager / non-Course-Manager users and /admin/ pages.
    """
    empty = {
        "nav_pending": {
            "batch_transfers": 0,
            "extensions": 0,
            "fee_changes": 0,
            "total": 0,
        }
    }

    user = getattr(request, "user", None)
    if not user or not user.is_authenticated or request.path.startswith("/admin/"):
        return empty

    is_manager = getattr(user, "is_manager", False)
    is_course_manager = getattr(user, "is_course_manager", False)
    if not (is_manager or is_course_manager):
        return empty

    batch_transfers = (
        BatchTransferRequest.objects.filter(
            status=BatchTransferRequest.Status.PENDING
        ).count()
        if is_manager
        else 0
    )
    fee_changes = (
        FeeChangeRequest.objects.filter(
            status=FeeChangeRequest.Status.PENDING
        ).count()
        if is_manager
        else 0
    )
    extensions = CourseExtensionRequest.objects.filter(
        status=CourseExtensionRequest.Status.PENDING
    ).count()

    return {
        "nav_pending": {
            "batch_transfers": batch_transfers,
            "extensions": extensions,
            "fee_changes": fee_changes,
            "total": batch_transfers + fee_changes + extensions,
        }
    }