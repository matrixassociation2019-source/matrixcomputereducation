from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from whatsapp.defaults import ensure_default_templates
from whatsapp.models import WhatsAppTemplate

META_TEMPLATE_MAPPINGS = {
    "FEE_OVERDUE": {
        "meta_template_name": "matrix_fee_overdue_reminder",
        "meta_language_code": "en",
        "meta_body_params": [
            "student_name", "institute_name", "courses", "amount",
            "due_date", "days_overdue", "remaining_fee", "counsellor_name",
        ],
    },
    "FEE_RECEIPT": {
        "meta_template_name": "matrix_fee_payment_receipt",
        "meta_language_code": "en",
        "meta_body_params": [
            "student_name", "amount", "payment_mode", "receipt_no",
            "remaining_fee", "institute_name",
        ],
    },
    "ADMISSION_WELCOME": {
        "meta_template_name": "matrix_admission_confirmed",
        "meta_language_code": "en",
        "meta_body_params": [
            "student_name", "institute_name", "courses", "joining_date", "center_name",
        ],
    },
    "STUDENT_ABSENT": {
        "meta_template_name": "matrix_student_absent_alert",
        "meta_language_code": "en",
        "meta_body_params": [
            "student_name", "date", "courses", "institute_name",
        ],
    },
    "STUDENT_LATE": {
        "meta_template_name": "matrix_student_late_alert",
        "meta_language_code": "en",
        "meta_body_params": [
            "student_name", "date", "courses", "institute_name", "remarks",
        ],
    },
    "STAFF_LATE_ALERT": {
        "meta_template_name": "matrix_staff_late_alert",
        "meta_language_code": "en",
        "meta_body_params": [
            "employee_name", "institute_name", "date", "center_name",
            "in_time", "late_display", "monthly_late_total",
        ],
    },
    "UNMARKED_ATTENDANCE_NUDGE": {
        "meta_template_name": "matrix_unmarked_attendance_nudge",
        "meta_language_code": "en",
        "meta_body_params": [
            "employee_name", "institute_name", "unmarked_count", "date",
        ],
    },
    "BATCH_TRAINER_ASSIGNED": {
        "meta_template_name": "matrix_batch_trainer_updated",
        "meta_language_code": "en",
        "meta_body_params": [
            "student_name", "institute_name", "center_name", "courses", "trainer_name",
        ],
    },
    "BATCH_TRANSFER_APPROVED": {
        "meta_template_name": "matrix_batch_transfer_approved",
        "meta_language_code": "en",
        "meta_body_params": [
            "student_name", "courses", "institute_name", "from_center",
            "from_batch", "to_center", "to_batch", "trainer_name",
        ],
    },
    "BATCH_TRANSFER_NEW_TRAINER": {
        "meta_template_name": "matrix_batch_transfer_trainer",
        "meta_language_code": "en",
        "meta_body_params": [
            "trainer_name", "institute_name", "date", "student_name",
            "student_mobile", "courses", "to_center", "to_batch", "from_batch",
        ],
    },
    "COURSE_EXTENSION_ALERT": {
        "meta_template_name": "matrix_course_extension_notice",
        "meta_language_code": "en",
        "meta_body_params": [
            "institute_name", "student_name", "courses",
        ],
    },
    "EXAM_CASH_HANDOVER_REMINDER": {
        "meta_template_name": "matrix_exam_cash_handover",
        "meta_language_code": "en",
        "meta_body_params": [
            "employee_name", "institute_name", "date", "amount",
        ],
    },
    "CERTIFICATE_READY": {
        "meta_template_name": "matrix_certificate_ready_pickup",
        "meta_language_code": "en",
        "meta_body_params": [
            "student_name", "courses", "center_name", "institute_name",
        ],
    },
    "MONTHLY_ATTENDANCE_PARENT": {
        "meta_template_name": "matrix_monthly_attendance_parent",
        "meta_language_code": "en",
        "meta_body_params": [
            "guardian_name", "student_name", "month_label", "institute_name",
            "courses", "present_days", "absent_days", "leave_days",
            "total_days", "attendance_pct",
        ],
    },
    "ENQUIRY_INFO": {
        "meta_template_name": "matrix_enquiry_info_details",
        "meta_language_code": "en",
        "meta_body_params": [
            "enquiry_name", "institute_name", "courses",
            "center_name", "preferred_batch", "counsellor_name",
        ],
    },
    "ENQUIRY_TELECALLER_UPDATE": {
        "meta_template_name": "matrix_enquiry_telecaller_update",
        "meta_language_code": "en",
        "meta_body_params": [
            "telecaller_name", "institute_name", "enquiry_name", "enquiry_mobile",
            "courses", "enquiry_status", "next_followup",
            "last_call_summary", "requested_by_name",
        ],
    },
}


class Command(BaseCommand):
    help = "Pre-populates Meta Cloud API template names, language codes, and body param order for MIS WhatsApp templates."

    def add_arguments(self, parser):
        parser.add_argument(
            "--only",
            nargs="+",
            metavar="EVENT_CODE",
            help="Seed only specific event_code(s), e.g., --only ENQUIRY_INFO FEE_OVERDUE",
        )
        parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Overwrite existing meta_template_name / meta_body_params edited in Template Studio.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview changes without writing to the database.",
        )

    def handle(self, *args, **options):
        only_codes = options.get("only")
        overwrite = options["overwrite"]
        dry_run = options["dry_run"]

        if only_codes:
            requested = [code.strip().upper() for code in only_codes if code.strip()]
            invalid = [code for code in requested if code not in META_TEMPLATE_MAPPINGS]
            if invalid:
                valid_list = ", ".join(META_TEMPLATE_MAPPINGS.keys())
                raise CommandError(
                    f"Unknown event code(s): {', '.join(invalid)}. Valid options: {valid_list}"
                )
            target_codes = requested
        else:
            target_codes = list(META_TEMPLATE_MAPPINGS.keys())

        if not dry_run:
            ensure_default_templates()

        updated_count = 0
        skipped_count = 0
        missing_count = 0

        existing_map = {
            tpl.event_code: tpl
            for tpl in WhatsAppTemplate.objects.filter(event_code__in=target_codes)
        }

        with transaction.atomic():
            for event_code in target_codes:
                cfg = META_TEMPLATE_MAPPINGS[event_code]
                tpl = existing_map.get(event_code)

                if not tpl:
                    missing_count += 1
                    self.stdout.write(
                        self.style.WARNING(f"[MISSING] {event_code} — not found in WhatsAppTemplate")
                    )
                    continue

                already_configured = bool((tpl.meta_template_name or "").strip())
                if already_configured and not overwrite:
                    skipped_count += 1
                    self.stdout.write(
                        f"[SKIPPED] {event_code} — already mapped to '{tpl.meta_template_name}' (use --overwrite to replace)"
                    )
                    continue

                param_count = len(cfg["meta_body_params"])
                if dry_run:
                    updated_count += 1
                    self.stdout.write(
                        self.style.NOTICE(
                            f"[DRY-RUN] {event_code} -> {cfg['meta_template_name']} ({cfg['meta_language_code']}, {param_count} params)"
                        )
                    )
                    continue

                tpl.meta_template_name = cfg["meta_template_name"]
                tpl.meta_language_code = cfg["meta_language_code"]
                tpl.meta_body_params = cfg["meta_body_params"]
                tpl.save(
                    update_fields=[
                        "meta_template_name",
                        "meta_language_code",
                        "meta_body_params",
                        "updated_at",
                    ]
                )
                updated_count += 1
                self.stdout.write(
                    self.style.SUCCESS(
                        f"[UPDATED] {event_code} -> {tpl.meta_template_name} ({tpl.meta_language_code}, {param_count} params)"
                    )
                )

        mode_label = "Dry run complete" if dry_run else "Done"
        self.stdout.write(
            self.style.SUCCESS(
                f"\n{mode_label}: {updated_count} updated, {skipped_count} skipped, {missing_count} missing."
            )
        )