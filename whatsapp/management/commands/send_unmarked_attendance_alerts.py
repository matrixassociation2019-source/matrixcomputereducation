from datetime import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from attendance.models import Attendance
from students.models import Student, StudentCourse
from whatsapp.services import (
    auto_attendance_alert_for_not_marked_students,
    get_provider,
    get_unmarked_nudge_map,
    get_user_display_name,
    get_user_phone,
    normalize_phone,
)


class Command(BaseCommand):
    help = (
        "Sends automated WhatsApp nudges to trainers who still have unmarked active "
        "student attendance for the target date (defaults to today in IST; requires meta_cloud_api)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            type=str,
            default="",
            help="Target date in YYYY-MM-DD format (defaults to today in IST).",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Ignore WHATSAPP_AUTO_SEND_UNMARKED_ATTENDANCE=False (still requires meta_cloud_api).",
        )
        parser.add_argument(
            "--include-already-sent",
            action="store_true",
            help="Send again even if a trainer was already nudged today.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview eligible trainers and skip counts without sending or logging.",
        )

    def _parse_target_date(self, raw_date: str):
        if not raw_date:
            return timezone.localdate()
        try:
            return datetime.strptime(raw_date.strip(), "%Y-%m-%d").date()
        except ValueError as exc:
            raise CommandError("Invalid --date format. Use YYYY-MM-DD (e.g., 2026-12-24).") from exc

    def _preview(self, target_date, skip_already_sent: bool):
        date_label = target_date.strftime("%d %b %Y")
        if target_date.weekday() == 6:
            self.stdout.write(self.style.WARNING(f"[DRY RUN] {date_label} is Sunday (weekly off). 0 alerts would be sent."))
            return

        active_qs = (
            StudentCourse.objects.filter(
                status=StudentCourse.Status.ACTIVE,
                student__status=Student.Status.ACTIVE,
                trainer__isnull=False,
            )
            .filter(Q(start_date__isnull=True) | Q(start_date__lte=target_date))
            .select_related("trainer", "trainer__employee_profile")
        )
        marked_sc_ids = set(
            Attendance.objects.filter(date=target_date).values_list("student_course_id", flat=True)
        )

        trainer_unmarked = {}
        for sc in active_qs:
            if sc.pk in marked_sc_ids:
                continue
            entry = trainer_unmarked.setdefault(sc.trainer_id, {"trainer": sc.trainer, "count": 0})
            entry["count"] += 1

        already_sent_map = get_unmarked_nudge_map(target_date) if skip_already_sent else {}
        would_send = 0
        skipped_sent = 0
        skipped_phone = 0

        self.stdout.write(self.style.NOTICE(f"[DRY RUN] Unmarked attendance alerts for {date_label}"))
        for trainer_id, info in trainer_unmarked.items():
            trainer = info["trainer"]
            name = get_user_display_name(trainer)
            if skip_already_sent and trainer_id in already_sent_map:
                skipped_sent += 1
                continue
            phone = normalize_phone(get_user_phone(trainer))
            if not phone:
                skipped_phone += 1
                self.stdout.write(f"  SKIP (No Phone): {name} ({info['count']} unmarked)")
                continue

            would_send += 1
            self.stdout.write(f"  WOULD SEND: {name} ({phone}) — {info['count']} unmarked student(s)")

        self.stdout.write(
            self.style.SUCCESS(
                f"[DRY RUN] {date_label}: would_send={would_send}, "
                f"already_sent={skipped_sent}, no_phone={skipped_phone}"
            )
        )

    def handle(self, *args, **options):
        target_date = self._parse_target_date(options["date"])
        skip_already_sent = not options["include_already_sent"]
        force = options["force"]
        dry_run = options["dry_run"]
        date_label = target_date.strftime("%d %b %Y")

        if dry_run:
            self._preview(target_date, skip_already_sent=skip_already_sent)
            return

        if target_date.weekday() == 6:
            self.stdout.write(self.style.WARNING(f"Skipped: {date_label} is Sunday (weekly off)."))
            return

        provider = get_provider()
        if provider != "meta_cloud_api":
            self.stdout.write(
                self.style.WARNING(
                    f"Skipped: WHATSAPP_PROVIDER is '{provider}' (auto-send requires 'meta_cloud_api')."
                )
            )
            return

        auto_enabled = getattr(settings, "WHATSAPP_AUTO_SEND_UNMARKED_ATTENDANCE", False)
        if not force and not auto_enabled:
            self.stdout.write(
                self.style.WARNING(
                    "Skipped: WHATSAPP_AUTO_SEND_UNMARKED_ATTENDANCE is False. "
                    "Enable it in .env or pass --force."
                )
            )
            return

        summary = auto_attendance_alert_for_not_marked_students(
            target_date,
            sent_by=None,
            skip_already_sent=skip_already_sent,
            force=force,
        )

        self.stdout.write(
            f"Unmarked attendance alerts ({date_label}): "
            f"sent={summary['sent']}, "
            f"skipped_already_sent={summary['skipped_already_sent']}, "
            f"skipped_no_phone={summary['skipped_no_phone']}, "
            f"failed={summary['failed']}"
        )

        if summary["failed"] > 0:
            raise CommandError(
                f"{summary['failed']} trainer WhatsApp alert(s) failed. Check WhatsAppLog for details."
            )

        self.stdout.write(self.style.SUCCESS("Unmarked attendance alert job completed cleanly."))