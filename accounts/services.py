import logging
from django.conf import settings
from django.core.mail import send_mail
from .models import PasswordResetOTP, User

logger = logging.getLogger(__name__)


def send_whatsapp_otp(mobile: str, otp: str) -> bool:
    """
    Hook your WhatsApp Business API / Twilio / Interakt / AiSensy client here.
    Returns True if accepted by gateway, False otherwise.
    """
    if not mobile:
        return False
    try:
        # Example placeholder for your WhatsApp API POST request:
        # response = requests.post(settings.WHATSAPP_API_URL, json={"to": mobile, "otp": otp}, timeout=5)
        # return response.status_code == 200
        logger.info("WhatsApp OTP dispatched to %s", mobile)
        return True
    except Exception as exc:
        logger.error("WhatsApp OTP failed for %s: %s", mobile, exc)
        return False


def send_email_otp(email: str, username: str, otp: str) -> bool:
    try:
        send_mail(
            subject="MIS Password Reset OTP",
            message=(
                f"Hello {username},\n\n"
                f"Your One-Time Password (OTP) to reset your MIS password is: {otp}\n"
                f"This OTP is valid for 10 minutes. Do not share it with anyone."
            ),
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@institute-mis.local"),
            recipient_list=[email],
            fail_silently=False,
        )
        return True
    except Exception as exc:
        logger.error("Email OTP failed for %s: %s", email, exc)
        return False


def dispatch_password_reset_otp(user: User) -> PasswordResetOTP:
    otp_obj, raw_otp = PasswordResetOTP.generate_for_user(user)

    email_sent = send_email_otp(user.email, user.username, raw_otp)
    whatsapp_sent = send_whatsapp_otp(otp_obj.mobile, raw_otp)

    otp_obj.sent_via_email = email_sent
    otp_obj.sent_via_whatsapp = whatsapp_sent
    otp_obj.save(update_fields=["sent_via_email", "sent_via_whatsapp"])

    return otp_obj