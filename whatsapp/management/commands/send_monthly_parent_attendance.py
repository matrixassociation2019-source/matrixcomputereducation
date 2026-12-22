from calendar import month_name
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from whatsapp.services import (
    auto_send_monthly_parent_attendance,
    get_monthly_parent_attendance_rows,
    get_provider,
)


class Command(BaseCommand):
    help = (
        "Sends automated monthly attendance WhatsApp reports to student guardians "
        "(defaults to the previous month; requires meta_cloud_api)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--month",
            type=str,
            default="",
            help="Target month in YYYY-MM format (defaults to the previous month in IST).",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Ignore WHATSAPP_AUTO_SEND_MONTHLY_ATTENDANCE=False (still requires meta_cloud_api).",
        )
        parser.add_argument(
            "--include-already-sent",
            action="store_true",
            help="Send again even if a parent already received this month's report.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview eligible parents and skip counts without sending or logging.",
        )

    def _parse_target_month(self, raw_month: str) -> tuple[int, int]:
        if not raw_month:
            prev_month_last_day = timezone.localdate().replace(day=1) - timedelta(days=1)
            return prev_month_last_day.year, prev_month_last_day.month

        try:
            y_str, m_str = raw_month.strip().split("-")
            year, month = int(y_str), int(m_str)
            if not (2000 <= year <= 2100 and 1 <= month <= 12):
                raise ValueError
            return year, month
        except (ValueError, TypeError) as exc:
            raise CommandError("Invalid --month format. Use YYYY-MM (e.g., 2026-12).") from exc

    def _preview(self, year: int, month: int, skip_already_sent: bool):
        rows = get_monthly_parent_attendance_rows(year, month)
        label = f"{month_name[month]} {year}"
        would_send = 0
        skipped_sent = 0
        skipped_phone = 0
        skipped_no_att = 0

        self.stdout.write(
            self.style.NOTICE(f"[DRY RUN] Monthly parent attendance report for {label}")
        )
        for row in rows:
            if row["total_days"] == 0:
                skipped_no_att += 1
                continue
            if skip_already_sent and row["last_sent"] is not None:
                skipped_sent += 1
                continue
            if not row["has_guardian_phone"]:
                skipped_phone += 1
                continue

            would_send += 1
            if would_send <= 10:
                self.stdout.write(
                    f"  WOULD SEND: {row['student'].name} -> {row['guardian_name']} "
                    f"({row['guardian_mobile']}) | {row['attendance_pct']}% "
                    f"({row['present_days']}/{row['total_days']})"
                )

        if would_send > 10:
            self.stdout.write(f"  ... and {would_send - 10} more eligible parent(s).")

        self.stdout.write(
            self.style.SUCCESS(
                f"[DRY RUN] {label}: would_send={would_send}, "
                f"already_sent={skipped_sent}, no_guardian_phone={skipped_phone}, "
                f"no_attendance={skipped_no_att}"
            )
        )

    def handle(self, *args, **options):
        year, month = self._parse_target_month(options["month"])
        skip_already_sent = not options["include_already_sent"]
        force = options["force"]
        dry_run = options["dry_run"]
        label = f"{month_name[month]} {year}"

        if dry_run:
            self._preview(year, month, skip_already_sent=skip_already_sent)
            return

        provider = get_provider()
        if provider != "meta_cloud_api":
            self.stdout.write(
                self.style.WARNING(
                    f"Skipped: WHATSAPP_PROVIDER is '{provider}' (auto-send requires 'meta_cloud_api')."
                )
            )
            return

        auto_enabled = getattr(settings, "WHATSAPP_AUTO_SEND_MONTHLY_ATTENDANCE", False)
        if not force and not auto_enabled:
            self.stdout.write(
                self.style.WARNING(
                    "Skipped: WHATSAPP_AUTO_SEND_MONTHLY_ATTENDANCE is False. "
                    "Enable it in .env or pass --force."
                )
            )
            return

        summary = auto_send_monthly_parent_attendance(
            year,
            month,
            sent_by=None,
            skip_already_sent=skip_already_sent,
            force=force,
        )

        self.stdout.write(
            f"Monthly parent attendance ({label}): "
            f"sent={summary['sent']}, "
            f"skipped_already_sent={summary['skipped_already_sent']}, "
            f"skipped_no_phone={summary['skipped_no_phone']}, "
            f"skipped_no_attendance={summary['skipped_no_attendance']}, "
            f"failed={summary['failed']}"
        )

        if summary["failed"] > 0:
            raise CommandError(
                f"{summary['failed']} parent WhatsApp report(s) failed. Check WhatsAppLog for details."
            )

        self.stdout.write(self.style.SUCCESS("Monthly parent attendance job completed cleanly."))