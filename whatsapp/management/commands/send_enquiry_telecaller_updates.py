from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from whatsapp.services import (
    auto_send_due_enquiry_telecaller_updates,
    get_due_enquiry_followups_queryset,
    get_provider,
    get_user_display_name,
    get_user_phone,
    normalize_phone,
)


class Command(BaseCommand):
    help = (
        "Sends automated WhatsApp ENQUIRY_TELECALLER_UPDATE reminders to assigned TeleCallers "
        "for due or overdue enquiry follow-ups (exact-time check; requires meta_cloud_api)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--lead-minutes",
            type=int,
            default=5,
            help="Send reminders up to N minutes before next_followup_at (default: 5; use 0 for exact time).",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Ignore WHATSAPP_AUTO_SEND_ENQUIRY_TELECALLER_UPDATE=False (still requires meta_cloud_api).",
        )
        parser.add_argument(
            "--include-already-sent",
            action="store_true",
            help="Include leads already marked followup_reminder_sent=True.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview eligible due/overdue follow-ups without sending or logging.",
        )

    def _preview(self, now, *, lead_minutes: int, include_already_reminded: bool):
        local_now = timezone.localtime(now)
        now_label = local_now.strftime("%d %b %Y, %I:%M %p IST")

        if local_now.weekday() == 6:
            self.stdout.write(
                self.style.WARNING(f"[DRY RUN] {now_label} is Sunday (weekly off). 0 alerts would be sent.")
            )
            return

        enquiries = list(
            get_due_enquiry_followups_queryset(
                now,
                lead_minutes=lead_minutes,
                include_already_reminded=include_already_reminded,
            )
        )

        would_send = 0
        skipped_phone = 0

        self.stdout.write(
            self.style.NOTICE(
                f"[DRY RUN] Due/overdue enquiry follow-ups at {now_label} (lead_minutes={lead_minutes})"
            )
        )
        for enq in enquiries:
            tc = enq.assigned_telecaller
            tc_name = get_user_display_name(tc)
            phone = normalize_phone(get_user_phone(tc))
            if not phone:
                skipped_phone += 1
                self.stdout.write(f"  SKIP (No Phone): {tc_name} — Lead: {enq.name} ({enq.mobile_no})")
                continue

            due_local = timezone.localtime(enq.next_followup_at)
            tag = "OVERDUE" if due_local < local_now - timedelta(minutes=15) else "DUE NOW"
            would_send += 1
            self.stdout.write(
                f"  WOULD SEND [{tag}]: {tc_name} ({phone}) — "
                f"Lead: {enq.name} ({enq.mobile_no}), Due: {due_local.strftime('%d %b %Y %I:%M %p')}"
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"[DRY RUN] Eligible={len(enquiries)}, would_send={would_send}, no_phone={skipped_phone}"
            )
        )

    def handle(self, *args, **options):
        now = timezone.now()
        local_now = timezone.localtime(now)
        now_label = local_now.strftime("%d %b %Y, %I:%M %p IST")
        lead_minutes = max(options["lead_minutes"], 0)
        include_already = options["include_already_sent"]
        force = options["force"]
        dry_run = options["dry_run"]

        if dry_run:
            self._preview(
                now,
                lead_minutes=lead_minutes,
                include_already_reminded=include_already,
            )
            return

        if local_now.weekday() == 6:
            self.stdout.write(self.style.WARNING(f"Skipped: {now_label} is Sunday (weekly off)."))
            return

        provider = get_provider()
        if provider != "meta_cloud_api":
            self.stdout.write(
                self.style.WARNING(
                    f"Skipped: WHATSAPP_PROVIDER is '{provider}' (auto-send requires 'meta_cloud_api')."
                )
            )
            return

        auto_enabled = getattr(settings, "WHATSAPP_AUTO_SEND_ENQUIRY_TELECALLER_UPDATE", False)
        if not force and not auto_enabled:
            self.stdout.write(
                self.style.WARNING(
                    "Skipped: WHATSAPP_AUTO_SEND_ENQUIRY_TELECALLER_UPDATE is False. "
                    "Enable it in .env or pass --force."
                )
            )
            return

        summary = auto_send_due_enquiry_telecaller_updates(
            now,
            lead_minutes=lead_minutes,
            sent_by=None,
            include_already_reminded=include_already,
            force=force,
        )

        self.stdout.write(
            f"Enquiry TeleCaller follow-up alerts ({now_label}): "
            f"sent={summary['sent']}, "
            f"skipped_already_sent={summary['skipped_already_sent']}, "
            f"skipped_no_phone={summary['skipped_no_phone']}, "
            f"failed={summary['failed']}"
        )

        if summary["failed"] > 0:
            raise CommandError(
                f"{summary['failed']} TeleCaller WhatsApp alert(s) failed. Check WhatsAppLog for details."
            )

        self.stdout.write(self.style.SUCCESS("Enquiry TeleCaller follow-up alert job completed cleanly."))