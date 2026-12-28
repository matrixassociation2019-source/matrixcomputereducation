from decimal import Decimal

from django.db.models import Sum

from accounts.models import FeeChangeRequest
from exams.models import StudentExam, TrainerFeeHandover
from students.models import BatchTransferRequest, CourseExtensionRequest


def _count_trainers_holding_exam_cash() -> int:
    """
    Counts trainers whose collected ₹250 exam fees exceed their recorded handovers.
    Matches DashboardView._build_exam_and_cert_desk and ManagerActionsView 1-to-1.
    """
    taken_by_trainer = {
        row["fee_collected_by"]: row["total"] or Decimal("0.00")
        for row in (
            StudentExam.objects.filter(
                exam_fee_status=StudentExam.FeeStatus.COLLECTED_BY_TRAINER,
                fee_collected_by__isnull=False,
            )
            .exclude(status=StudentExam.Status.CANCELLED)
            .values("fee_collected_by")
            .annotate(total=Sum("exam_fee"))
        )
    }
    if not taken_by_trainer:
        return 0

    given_by_trainer = {
        row["trainer"]: row["total"] or Decimal("0.00")
        for row in (
            TrainerFeeHandover.objects.filter(trainer_id__in=taken_by_trainer.keys())
            .values("trainer")
            .annotate(total=Sum("amount"))
        )
    }

    return sum(
        1
        for tid, taken in taken_by_trainer.items()
        if (taken - given_by_trainer.get(tid, Decimal("0.00"))) > 0
    )


def manager_pending_approvals(request):
    """
    Provides live pending approval counts for navbar badges.
    Runs 0 DB queries for non-Manager / non-Course-Manager users and /admin/ pages.
    """
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated or request.path.startswith("/admin/"):
        return {}
    empty = {
        "nav_pending": {
            "batch_transfers": 0,
            "extensions": 0,
            "fee_changes": 0,
            "cash_handovers": 0,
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

    extensions = CourseExtensionRequest.objects.filter(
        status=CourseExtensionRequest.Status.PENDING
    ).count()

    if is_manager:
        batch_transfers = BatchTransferRequest.objects.filter(
            status=BatchTransferRequest.Status.PENDING
        ).count()
        fee_changes = FeeChangeRequest.objects.filter(
            status=FeeChangeRequest.Status.PENDING
        ).count()
        cash_handovers = _count_trainers_holding_exam_cash()
    else:
        batch_transfers = 0
        fee_changes = 0
        cash_handovers = 0

    return {
        "nav_pending": {
            "batch_transfers": batch_transfers,
            "extensions": extensions,
            "fee_changes": fee_changes,
            "cash_handovers": cash_handovers,
            "total": batch_transfers + fee_changes + extensions + cash_handovers,
        }
    }