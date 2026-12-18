import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from accounts.models import RoleChoices, User
from attendance.models import StaffTimeLog
from students.models import InstallmentSchedule, Student

from .defaults import ensure_default_templates
from .models import RecipientType, WhatsAppLog, WhatsAppTemplate


class _SafeFormatDict(dict):
    """Returns empty string for missing placeholders so templates never raise KeyError."""
    def __missing__(self, key):
        return ""


def get_provider() -> str:
    return getattr(settings, "WHATSAPP_PROVIDER", "wa_me")


def normalize_phone(raw_phone: str) -> str:
    """Converts Indian local formats (e.g., 98765-43210, +91 9876543210) to E.164 digits without '+'."""
    digits = re.sub(r"\D+", "", str(raw_phone or ""))
    if not digits:
        return ""
    if digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    country_code = getattr(settings, "WHATSAPP_COUNTRY_CODE", "91")
    if len(digits) == 10:
        return f"{country_code}{digits}"
    return digits


def get_user_phone(user: User) -> str:
    """Fetches staff mobile number from 1-to-1 Employee profile (or User.mobile_no if present)."""
    if not user:
        return ""
    emp = getattr(user, "employee_profile", None)
    if emp and getattr(emp, "mobile_no", ""):
        return emp.mobile_no
    return getattr(user, "mobile_no", "") or ""


def get_user_display_name(user: User) -> str:
    if not user:
        return ""
    return user.get_full_name().strip() or user.username


def render_template_body(body: str, context: dict) -> str:
    try:
        return (body or "").format_map(_SafeFormatDict(context))
    except (ValueError, IndexError):
        return body or ""


def user_can_use_template(user: User, template: WhatsAppTemplate) -> bool:
    if not template.is_active:
        return False
    if getattr(user, "is_manager", False) or user.is_superuser:
        return True
    allowed = set(template.allowed_sender_roles or [])
    if not allowed:
        return True
    user_roles = set(user.groups.values_list("name", flat=True))
    return bool(user_roles & allowed)


def _format_minutes(total_mins: int) -> str:
    if total_mins <= 0:
        return "0m"
    hrs, rem = divmod(total_mins, 60)
    return f"{hrs}h {rem}m" if hrs else f"{rem}m"


def resolve_context_and_recipients(
    student_id=None,
    schedule_id=None,
    timelog_id=None,
    target_user_id=None,
    extra=None,
):
    """
    Collects dynamic placeholder values AND selectable recipient options
    (Student, Guardian, Trainer, Counsellor, Batch/Course Manager, Manager, Staff)
    for the WhatsApp preview modal.
    """
    today = timezone.localdate()
    institute_name = getattr(settings, "WHATSAPP_INSTITUTE_NAME", "Matrix Computer Education")
    context = {
        "institute_name": institute_name,
        "date": today.strftime("%d %b %Y"),
    }
    recipients = []
    seen_keys = set()
    reference_key = ""
    student = None
    target_user = None

    def _add_recipient(r_type, label, name, phone, user_id=None):
        norm = normalize_phone(phone)
        key = (r_type, norm, user_id or "")
        if key in seen_keys:
            return
        seen_keys.add(key)
        recipients.append({
            "recipient_type": r_type,
            "label": label,
            "name": name,
            "phone": norm,
            "has_phone": bool(norm),
            "user_id": user_id,
        })

    # 1. InstallmentSchedule (Overdue Fee Reminder)
    if str(schedule_id or "").isdigit():
        sched = (
            InstallmentSchedule.objects.select_related("student", "student__counsellor")
            .filter(pk=int(schedule_id))
            .first()
        )
        if sched:
            student = sched.student
            reference_key = f"schedule:{sched.pk}"
            days_overdue = max((today - sched.due_date).days, 0) if sched.due_date else 0
            context.update({
                "amount": f"{sched.amount:,.0f}",
                "due_date": sched.due_date.strftime("%d %b %Y") if sched.due_date else "",
                "days_overdue": str(days_overdue),
                "remarks": sched.remarks or "",
            })

    # 2. Student context (direct or via schedule)
    if not student and str(student_id or "").isdigit():
        student = (
            Student.objects.select_related("counsellor")
            .prefetch_related("enrollments__course", "enrollments__center", "enrollments__trainer")
            .filter(pk=int(student_id))
            .first()
        )
        if student and not reference_key:
            reference_key = f"student:{student.pk}"

    if student:
        enrollments = list(
            student.enrollments.select_related("course", "center", "trainer").order_by("status", "pk")
        )
        course_names = ", ".join(e.course.name for e in enrollments if e.course) or "Enrolled Course"
        primary_center = next((e.center.name for e in enrollments if e.center), institute_name)
        primary_trainer = next((e.trainer for e in enrollments if e.trainer), None)

        context.update({
            "student_name": student.name,
            "recipient_name": student.name,
            "courses": course_names,
            "center_name": primary_center,
            "joining_date": student.joining_date.strftime("%d %b %Y") if student.joining_date else "",
            "remaining_fee": f"{student.remaining_fee:,.0f}",
            "counsellor_name": get_user_display_name(student.counsellor) or "Institute Desk",
            "trainer_name": get_user_display_name(primary_trainer) or "Trainer",
        })

        _add_recipient(RecipientType.STUDENT, f"Student — {student.name}", student.name, student.mobile_no)
        if student.guardian_mobile or student.guardian_name:
            g_name = student.guardian_name or f"{student.name}'s Guardian"
            _add_recipient(RecipientType.GUARDIAN, f"Guardian — {g_name}", g_name, student.guardian_mobile)
        if student.counsellor:
            c_name = get_user_display_name(student.counsellor)
            _add_recipient(
                RecipientType.COUNSELLOR,
                f"Counsellor — {c_name}",
                c_name,
                get_user_phone(student.counsellor),
                user_id=student.counsellor_id,
            )
        for e in enrollments:
            if e.trainer:
                t_name = get_user_display_name(e.trainer)
                _add_recipient(
                    RecipientType.TRAINER,
                    f"Trainer ({e.course.code}) — {t_name}",
                    t_name,
                    get_user_phone(e.trainer),
                    user_id=e.trainer_id,
                )

    # 3. StaffTimeLog (Staff Late Alert)
    if str(timelog_id or "").isdigit():
        log = StaffTimeLog.objects.select_related("staff", "center").filter(pk=int(timelog_id)).first()
        if log:
            target_user = log.staff
            reference_key = f"timelog:{log.pk}"
            month_late = (
                StaffTimeLog.objects.filter(
                    staff=log.staff,
                    date__year=log.date.year,
                    date__month=log.date.month,
                ).aggregate(total=Sum("late_minutes"))["total"]
                or 0
            )
            emp_name = get_user_display_name(log.staff)
            context.update({
                "employee_name": emp_name,
                "recipient_name": emp_name,
                "date": log.date.strftime("%d %b %Y"),
                "in_time": log.in_time.strftime("%I:%M %p") if log.in_time else "--",
                "late_display": log.late_display,
                "center_name": log.center.name if log.center else institute_name,
                "monthly_late_total": _format_minutes(month_late),
            })

    # 4. Direct Staff / User Target (Employee profile, Trainer nudge, ₹250 handover)
    if not target_user and str(target_user_id or "").isdigit():
        target_user = User.objects.select_related("employee_profile").filter(pk=int(target_user_id)).first()
        if target_user and not reference_key:
            reference_key = f"user:{target_user.pk}:{today.isoformat()}"

    if target_user:
        emp_name = get_user_display_name(target_user)
        context.setdefault("employee_name", emp_name)
        context.setdefault("recipient_name", emp_name)
        r_type = RecipientType.STAFF
        if getattr(target_user, "is_trainer", False):
            r_type = RecipientType.TRAINER
        elif getattr(target_user, "is_counsellor", False):
            r_type = RecipientType.COUNSELLOR
        _add_recipient(
            r_type,
            f"Staff — {emp_name}",
            emp_name,
            get_user_phone(target_user),
            user_id=target_user.pk,
        )

    # 5. Add active role contacts (Managers, Batch Managers, Course Managers) for escalations
    role_map = [
        (RoleChoices.MANAGER, RecipientType.MANAGER, "Manager"),
        (RoleChoices.BATCH_MANAGER, RecipientType.BATCH_MANAGER, "Batch Manager"),
        (RoleChoices.COURSE_MANAGER, RecipientType.COURSE_MANAGER, "Course Manager"),
    ]
    for role_code, r_type, role_label in role_map:
        role_users = (
            User.objects.filter(groups__name=role_code, is_active=True)
            .select_related("employee_profile")
            .distinct()
            .order_by("first_name", "username")[:5]
        )
        for ru in role_users:
            r_name = get_user_display_name(ru)
            _add_recipient(
                r_type,
                f"{role_label} — {r_name}",
                r_name,
                get_user_phone(ru),
                user_id=ru.pk,
            )

    if extra:
        for k, v in extra.items():
            if v is not None and v != "":
                context[k] = str(v)

    return {
        "context": context,
        "recipients": recipients,
        "reference_key": reference_key,
        "student": student,
        "target_user": target_user,
    }


def _send_via_meta_cloud_api(phone: str, message_text: str) -> tuple[bool, str, str]:
    """
    Sends message via official Meta WhatsApp Cloud API using Python stdlib (no extra packages).
    Returns (success, external_message_id, error_message).
    """
    phone_number_id = getattr(settings, "WHATSAPP_META_PHONE_NUMBER_ID", "").strip()
    access_token = getattr(settings, "WHATSAPP_META_ACCESS_TOKEN", "").strip()
    api_version = getattr(settings, "WHATSAPP_META_API_VERSION", "v21.0").strip()

    if not phone_number_id or not access_token:
        return False, "", "Meta Cloud API credentials are missing in .env."

    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": phone,
        "type": "text",
        "text": {"preview_url": False, "body": message_text},
    }
    req = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            msg_id = (data.get("messages") or [{}])[0].get("id", "")
            return True, msg_id, ""
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        return False, "", f"Meta API HTTP {exc.code}: {detail[:300]}"
    except URLError as exc:
        return False, "", f"Network error: {exc.reason}"


def dispatch_whatsapp(
    *,
    event_code: str,
    recipient_phone: str,
    recipient_name: str,
    recipient_type: str,
    message_text: str,
    sent_by=None,
    template=None,
    student=None,
    target_user=None,
    reference_key: str = "",
) -> dict:
    """
    Single dispatch entrypoint used across the entire MIS.
    - wa_me mode: logs dispatch and returns pre-filled https://wa.me/... link.
    - meta_cloud_api mode: calls Meta Graph API directly and logs delivery status.
    """
    norm_phone = normalize_phone(recipient_phone)
    if not norm_phone:
        return {"ok": False, "error": "Recipient has no valid mobile number."}

    provider = get_provider()
    wa_url = f"https://wa.me/{norm_phone}?text={quote(message_text)}"

    if provider == "meta_cloud_api":
        ok, msg_id, err = _send_via_meta_cloud_api(norm_phone, message_text)
        log = WhatsAppLog.objects.create(
            template=template,
            event_code=event_code,
            provider=provider,
            recipient_type=recipient_type,
            recipient_name=recipient_name,
            recipient_phone=norm_phone,
            student=student,
            target_user=target_user,
            reference_key=reference_key,
            rendered_message=message_text,
            status=WhatsAppLog.Status.SENT if ok else WhatsAppLog.Status.FAILED,
            external_message_id=msg_id,
            error_message=err,
            sent_by=sent_by,
        )
        return {
            "ok": ok,
            "provider": provider,
            "log_id": log.pk,
            "wa_url": wa_url,
            "error": err,
        }

    # Free wa.me click-to-chat mode
    log = WhatsAppLog.objects.create(
        template=template,
        event_code=event_code,
        provider="wa_me",
        recipient_type=recipient_type,
        recipient_name=recipient_name,
        recipient_phone=norm_phone,
        student=student,
        target_user=target_user,
        reference_key=reference_key,
        rendered_message=message_text,
        status=WhatsAppLog.Status.OPENED_WAME,
        sent_by=sent_by,
    )
    return {
        "ok": True,
        "provider": "wa_me",
        "log_id": log.pk,
        "wa_url": wa_url,
        "error": "",
    }


def send_staff_late_auto_alert(timelog: StaffTimeLog):
    """
    Optional silent background alert when WHATSAPP_PROVIDER=meta_cloud_api
    AND WHATSAPP_AUTO_SEND_STAFF_LATE=True in .env.
    No-op in free wa_me mode (where Manager uses the 1-click button instead).
    """
    if get_provider() != "meta_cloud_api":
        return None
    if not getattr(settings, "WHATSAPP_AUTO_SEND_STAFF_LATE", False):
        return None
    if not timelog or timelog.late_minutes <= 0:
        return None

    ensure_default_templates()
    tpl = WhatsAppTemplate.objects.filter(event_code="STAFF_LATE_ALERT", is_active=True).first()
    if not tpl:
        return None

    phone = get_user_phone(timelog.staff)
    if not phone:
        return None

    resolved = resolve_context_and_recipients(timelog_id=timelog.pk)
    body = render_template_body(tpl.body, resolved["context"])
    return dispatch_whatsapp(
        event_code=tpl.event_code,
        recipient_phone=phone,
        recipient_name=get_user_display_name(timelog.staff),
        recipient_type=RecipientType.STAFF,
        message_text=body,
        sent_by=None,
        template=tpl,
        target_user=timelog.staff,
        reference_key=resolved["reference_key"],
    )