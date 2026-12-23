import logging
from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.utils import timezone

from enquiries.models import Enquiry
from whatsapp.services import get_provider, send_enquiry_telecaller_update_whatsapp

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Sends due follow-up reminder messages to the assigned TeleCaller."

    def handle(self, *args, **options):
        now = timezone.now()
        due_enquiries = (
            Enquiry.objects.filter(
                next_followup_at__lte=now,
                followup_reminder_sent=False,
                assigned_telecaller__isnull=False,
            )
            .exclude(status__in=[Enquiry.Status.CONVERTED, Enquiry.Status.NOT_INTERESTED])
            .select_related("assigned_telecaller", "assigned_telecaller__employee_profile")
            .prefetch_related("interested_courses")
        )

        use_meta_whatsapp = get_provider() == "meta_cloud_api"
        sent_count = 0

        for enquiry in due_enquiries:
            telecaller = enquiry.assigned_telecaller
            delivered_any = False

            message_text = (
                f"Follow-Up Reminder for {telecaller.get_full_name() or telecaller.username}:\n"
                f"Student: {enquiry.name}\n"
                f"Mobile: {enquiry.mobile_no}\n"
                f"Scheduled Time: {timezone.localtime(enquiry.next_followup_at).strftime('%d %b %Y, %I:%M %p')}\n"
                f"Please call the student and log the outcome in Matrix MIS."
            )

            # 1. Send Email to TeleCaller
            if telecaller.email:
                try:
                    send_mail(
                        subject=f"Follow-Up Due: {enquiry.name} ({enquiry.mobile_no})",
                        message=message_text,
                        from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@matrix-mis.local"),
                        recipient_list=[telecaller.email],
                        fail_silently=False,
                    )
                    delivered_any = True
                except Exception as exc:
                    logger.error("Email reminder failed for Enquiry #%s: %s", enquiry.pk, exc)

            # 2. Direct WhatsApp via Meta Cloud API when enabled
            if use_meta_whatsapp:
                res = send_enquiry_telecaller_update_whatsapp(
                    enquiry,
                    telecaller=telecaller,
                    sent_by=None,
                    custom_note="Scheduled follow-up is now due.",
                )
                if res.get("ok"):
                    delivered_any = True
                else:
                    logger.warning("WhatsApp reminder skipped/failed for Enquiry #%s: %s", enquiry.pk, res.get("error"))

            if delivered_any:
                enquiry.followup_reminder_sent = True
                enquiry.save(update_fields=["followup_reminder_sent"])
                sent_count += 1

        self.stdout.write(self.style.SUCCESS(f"Processed {sent_count} TeleCaller follow-up reminders."))