from datetime import datetime, time,timedelta
import json
import re
import requests
from calendar import month_name
from string import Formatter
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from django.conf import settings
from django.db.models import Q, Sum
from django.utils import timezone

from accounts.models import RoleChoices, User
from attendance.models import StaffTimeLog
from students.models import InstallmentSchedule, Student

from .defaults import ensure_default_templates
from .models import RecipientType, SUCCESS_LOG_STATUSES, WhatsAppLog, WhatsAppTemplate


class _SafeFormatDict(dict):
    """Returns empty string for missing placeholders so templates never raise KeyError."""
    def __missing__(self, key):
        return ""


def get_provider() -> str:
    return getattr(settings, "WHATSAPP_PROVIDER", "wa_me")


def is_meta_configured() -> bool:
    return bool(
        getattr(settings, "WHATSAPP_META_PHONE_NUMBER_ID", "").strip()
        and getattr(settings, "WHATSAPP_META_ACCESS_TOKEN", "").strip()
    )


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


def _extract_body_placeholders(body: str) -> list[str]:
    """Extracts {placeholder} names in order of appearance from a template body."""
    names = []
    try:
        for _, field_name, _, _ in Formatter().parse(body or ""):
            if field_name:
                names.append(field_name)
    except ValueError:
        return []
    return names


def _sanitize_meta_param(value) -> str:
    """
    Meta rejects template text parameters containing newlines, tabs,
    more than 4 consecutive spaces, or empty strings (errors #132018 / #100).
    """
    text = str(value or "")
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r" {2,}", " ", text).strip()
    if not text:
        return "—"
    return text[:1024]


def _build_meta_body_params(template: WhatsAppTemplate, template_context: dict | None) -> list[str]:
    """Maps template_context into ordered Meta {{1}}, {{2}}, ... parameter strings."""
    if not template or not template_context:
        return []
    param_keys = list(template.meta_body_params or [])
    if not param_keys:
        param_keys = _extract_body_placeholders(template.body)
    return [_sanitize_meta_param(template_context.get(key, "")) for key in param_keys]


def _parse_meta_http_error(exc: HTTPError) -> str:
    raw = exc.read().decode("utf-8", errors="ignore")
    try:
        err_obj = json.loads(raw).get("error") or {}
        code = err_obj.get("code", exc.code)
        msg = err_obj.get("message") or raw[:200]
        details = (err_obj.get("error_data") or {}).get("details")
        if details:
            return f"Meta API [{code}]: {msg} ({details})"
        return f"Meta API [{code}]: {msg}"
    except ValueError:
        return f"Meta API HTTP {exc.code}: {raw[:250]}"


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


def _send_via_meta_cloud_api(
    phone: str,
    message_text: str,
    *,
    meta_template_name: str = "",
    language_code: str = "en",
    body_params: list[str] | None = None,
) -> tuple[bool, str, str]:
    """
    Sends message via official Meta WhatsApp Cloud API v27.0 using Python stdlib.
    - When `meta_template_name` is set: sends `type: "template"` (works 24/7 outside 24h window).
    - Otherwise: sends `type: "text"` (works inside active 24h customer-service window).
    Returns (success, external_message_id, error_message).
    """
    phone_number_id = getattr(settings, "WHATSAPP_META_PHONE_NUMBER_ID", "").strip()
    access_token = getattr(settings, "WHATSAPP_META_ACCESS_TOKEN", "").strip()
    api_version = getattr(settings, "WHATSAPP_META_API_VERSION", "v27.0").strip() or "v27.0"

    if not phone_number_id or not access_token:
        return False, "", "Meta Cloud API credentials (Phone Number ID / Access Token) are missing in environment."

    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    clean_tpl_name = (meta_template_name or "").strip()

    if clean_tpl_name:
        template_obj = {
            "name": clean_tpl_name,
            "language": {"code": (language_code or "en").strip() or "en"},
        }
        if body_params:
            template_obj["components"] = [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": _sanitize_meta_param(p)}
                        for p in body_params
                    ],
                }
            ]
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": phone,
            "type": "template",
            "template": template_obj,
        }
    else:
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
        return False, "", _parse_meta_http_error(exc)
    except (URLError, TimeoutError, OSError) as exc:
        return False, "", f"Network error: {getattr(exc, 'reason', str(exc))}"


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
    template_context: dict | None = None,
) -> dict:
    """
    Single dispatch entrypoint used across the entire MIS.
    - wa_me mode: logs dispatch and returns pre-filled https://wa.me/... link.
    - meta_cloud_api mode: calls Meta Graph API v27.0 directly (using approved Meta template
      if `template.meta_template_name` is set, else free-form text) and logs wamid.
    """
    norm_phone = normalize_phone(recipient_phone)
    if not norm_phone:
        return {"ok": False, "error": "Recipient has no valid mobile number."}

    provider = get_provider()
    wa_url = f"https://wa.me/{norm_phone}?text={quote(message_text)}"

    if provider == "meta_cloud_api":
        meta_tpl_name = (getattr(template, "meta_template_name", "") or "").strip() if template else ""
        meta_lang = (getattr(template, "meta_language_code", "") or "en").strip() if template else "en"
        body_params = _build_meta_body_params(template, template_context) if meta_tpl_name else None

        ok, msg_id, err = _send_via_meta_cloud_api(
            norm_phone,
            message_text,
            meta_template_name=meta_tpl_name,
            language_code=meta_lang,
            body_params=body_params,
        )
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
            "mode": "template" if meta_tpl_name else "text",
            "log_id": log.pk,
            "external_message_id": msg_id,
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
        "mode": "wa_me",
        "log_id": log.pk,
        "external_message_id": "",
        "wa_url": wa_url,
        "error": "",
    }


def send_meta_test_message(recipient_phone: str, *, sent_by=None) -> dict:
    """
    Sends Meta's pre-approved `hello_world` (en_US) test template directly to verify
    Phone Number ID and Access Token — works even while WHATSAPP_PROVIDER is still 'wa_me'.
    """
    norm_phone = normalize_phone(recipient_phone)
    if not norm_phone:
        return {"ok": False, "error": "Enter a valid 10-digit mobile number (must be whitelisted in Meta Test Mode)."}

    ok, msg_id, err = _send_via_meta_cloud_api(
        norm_phone,
        "Meta Cloud API connection test (hello_world template).",
        meta_template_name="hello_world",
        language_code="en_US",
        body_params=None,
    )
    log = WhatsAppLog.objects.create(
        event_code="META_API_TEST",
        provider="meta_cloud_api",
        recipient_type=RecipientType.CUSTOM,
        recipient_name=f"Meta Test ({norm_phone})",
        recipient_phone=norm_phone,
        rendered_message="[Meta Test Template: hello_world (en_US)]",
        status=WhatsAppLog.Status.SENT if ok else WhatsAppLog.Status.FAILED,
        external_message_id=msg_id,
        error_message=err,
        sent_by=sent_by,
    )
    return {"ok": ok, "log_id": log.pk, "external_message_id": msg_id, "error": err}


def process_meta_webhook_payload(payload: dict) -> int:
    """
    Updates WhatsAppLog delivery status (SENT -> DELIVERED -> READ / FAILED)
    from Meta Cloud API webhook notifications. Returns number of logs updated.
    """
    status_map = {
        "sent": WhatsAppLog.Status.SENT,
        "delivered": WhatsAppLog.Status.DELIVERED,
        "read": WhatsAppLog.Status.READ,
        "failed": WhatsAppLog.Status.FAILED,
    }
    status_rank = {
        WhatsAppLog.Status.SENT: 1,
        WhatsAppLog.Status.DELIVERED: 2,
        WhatsAppLog.Status.READ: 3,
    }

    updated = 0
    now = timezone.now()

    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            for st in value.get("statuses") or []:
                wamid = (st.get("id") or "").strip()
                new_status = status_map.get((st.get("status") or "").lower())
                if not wamid or not new_status:
                    continue

                log = WhatsAppLog.objects.filter(external_message_id=wamid).first()
                if not log:
                    continue

                # Avoid downgrading out-of-order webhooks (e.g., READ -> DELIVERED)
                if new_status in status_rank and log.status in status_rank:
                    if status_rank[new_status] <= status_rank[log.status]:
                        continue
                if new_status == WhatsAppLog.Status.FAILED and log.status in (
                    WhatsAppLog.Status.DELIVERED,
                    WhatsAppLog.Status.READ,
                ):
                    continue

                err_msg = log.error_message
                if new_status == WhatsAppLog.Status.FAILED:
                    errs = st.get("errors") or []
                    if errs:
                        e0 = errs[0]
                        code = e0.get("code", "")
                        title = e0.get("title") or e0.get("message") or "Delivery failed"
                        details = (e0.get("error_data") or {}).get("details") or ""
                        err_msg = f"Meta Webhook [{code}]: {title}" + (f" ({details})" if details else "")
                    else:
                        err_msg = "Meta Webhook reported delivery failure."

                log.status = new_status
                log.error_message = err_msg
                log.status_updated_at = now
                log.save(update_fields=["status", "error_message", "status_updated_at"])
                updated += 1

    return updated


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
        template_context=resolved["context"],
    )


def get_unmarked_nudge_map(target_date=None) -> dict:
    """
    Returns {trainer_id: latest WhatsAppLog} for UNMARKED_ATTENDANCE_NUDGE on target_date.
    Used to show 'Sent HH:MM' badges and prevent duplicate auto-alerts.
    """
    target_date = target_date or timezone.localdate()
    date_iso = target_date.isoformat()
    logs = (
        WhatsAppLog.objects.filter(
            event_code="UNMARKED_ATTENDANCE_NUDGE",
            reference_key__endswith=f":{date_iso}",
            status__in=SUCCESS_LOG_STATUSES,
        )
        .select_related("sent_by")
        .order_by("-sent_at")
    )
    nudge_map = {}
    for log in logs:
        if log.target_user_id and log.target_user_id not in nudge_map:
            nudge_map[log.target_user_id] = log
    return nudge_map


def send_unmarked_attendance_alert_to_trainer(
    trainer: User,
    *,
    target_date=None,
    unmarked_count: int = 0,
    sent_by=None,
) -> dict:
    """
    Sends the UNMARKED_ATTENDANCE_NUDGE alert to a single trainer.
    Works in both free `wa_me` mode and `meta_cloud_api` mode.
    """
    target_date = target_date or timezone.localdate()
    if not trainer or unmarked_count <= 0:
        return {"ok": False, "error": "No unmarked students found for this trainer."}

    ensure_default_templates()
    tpl = WhatsAppTemplate.objects.filter(
        event_code="UNMARKED_ATTENDANCE_NUDGE", is_active=True
    ).first()
    if not tpl:
        return {"ok": False, "error": "UNMARKED_ATTENDANCE_NUDGE template is missing or inactive."}

    phone = get_user_phone(trainer)
    if not phone:
        return {"ok": False, "error": f"{get_user_display_name(trainer)} has no mobile number saved."}

    ref_key = f"unmarked:{trainer.pk}:{target_date.isoformat()}"
    resolved = resolve_context_and_recipients(
        target_user_id=trainer.pk,
        extra={
            "unmarked_count": str(unmarked_count),
            "date": target_date.strftime("%d %b %Y"),
        },
    )
    body = render_template_body(tpl.body, resolved["context"])

    return dispatch_whatsapp(
        event_code=tpl.event_code,
        recipient_phone=phone,
        recipient_name=get_user_display_name(trainer),
        recipient_type=RecipientType.TRAINER,
        message_text=body,
        sent_by=sent_by,
        template=tpl,
        target_user=trainer,
        reference_key=ref_key,
        template_context=resolved["context"],
    )


def auto_attendance_alert_for_not_marked_students(
    target_date=None,
    *,
    sent_by=None,
    skip_already_sent: bool = True,
    force: bool = False,
) -> dict:
    """
    Mirrors `send_staff_late_auto_alert`:
    - Background / Cron mode (force=False): runs silently ONLY when
      WHATSAPP_PROVIDER=meta_cloud_api AND WHATSAPP_AUTO_SEND_UNMARKED_ATTENDANCE=True.
    - Manager 1-click mode (force=True): runs immediately in meta_cloud_api mode
      for all trainers with unmarked active students on `target_date`.
    """
    from attendance.models import Attendance
    from students.models import StudentCourse

    target_date = target_date or timezone.localdate()
    summary = {"sent": 0, "skipped_already_sent": 0, "skipped_no_phone": 0, "failed": 0, "results": []}

    # Skip Sundays (weekly off)
    if target_date.weekday() == 6:
        return summary

    if get_provider() != "meta_cloud_api":
        return summary
    if not force and not getattr(settings, "WHATSAPP_AUTO_SEND_UNMARKED_ATTENDANCE", False):
        return summary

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

    for trainer_id, info in trainer_unmarked.items():
        if skip_already_sent and trainer_id in already_sent_map:
            summary["skipped_already_sent"] += 1
            continue

        trainer = info["trainer"]
        if not normalize_phone(get_user_phone(trainer)):
            summary["skipped_no_phone"] += 1
            continue

        res = send_unmarked_attendance_alert_to_trainer(
            trainer,
            target_date=target_date,
            unmarked_count=info["count"],
            sent_by=sent_by,
        )
        summary["results"].append({"trainer_id": trainer_id, **res})
        if res.get("ok"):
            summary["sent"] += 1
        else:
            summary["failed"] += 1

    return summary


def get_monthly_attendance_log_map(year: int, month: int) -> dict:
    """
    Returns {student_id: latest WhatsAppLog} for MONTHLY_ATTENDANCE_PARENT in YYYY-MM.
    Used to show 'Sent' badges and prevent duplicate monthly dispatches.
    """
    ym = f"{year}-{month:02d}"
    logs = (
        WhatsAppLog.objects.filter(
            event_code="MONTHLY_ATTENDANCE_PARENT",
            reference_key__endswith=f":{ym}",
            status__in=SUCCESS_LOG_STATUSES,
        )
        .select_related("sent_by")
        .order_by("-sent_at")
    )
    sent_map = {}
    for log in logs:
        if log.student_id and log.student_id not in sent_map:
            sent_map[log.student_id] = log
    return sent_map


def get_monthly_parent_attendance_rows(
    year: int,
    month: int,
    *,
    center_id: str = "",
    batch_id: str = "",
    trainer_id: str = "",
    only_low: bool = False,
    only_unsent: bool = False,
    search_q: str = "",
) -> list:
    """
    Builds per-student monthly attendance stats for parent WhatsApp reporting.
    Deduplicates by distinct date so multi-course students aren't double-counted.
    """
    from attendance.models import Attendance
    from students.models import StudentCourse

    enrollments_qs = (
        StudentCourse.objects.exclude(status=StudentCourse.Status.DROPPED)
        .filter(student__status=Student.Status.ACTIVE)
        .select_related("student", "course", "center", "batch", "trainer")
    )
    if center_id:
        enrollments_qs = enrollments_qs.filter(center_id=center_id)
    if batch_id:
        enrollments_qs = enrollments_qs.filter(batch_id=batch_id)
    if trainer_id:
        enrollments_qs = enrollments_qs.filter(trainer_id=trainer_id)
    if search_q:
        enrollments_qs = enrollments_qs.filter(
            Q(student__name__icontains=search_q)
            | Q(student__mobile_no__icontains=search_q)
            | Q(student__guardian_name__icontains=search_q)
            | Q(student__guardian_mobile__icontains=search_q)
        )

    student_map = {}
    sc_ids = []
    for sc in enrollments_qs.order_by("student__name", "course__code"):
        sc_ids.append(sc.pk)
        entry = student_map.setdefault(
            sc.student_id,
            {
                "student": sc.student,
                "courses": [],
                "centers": [],
                "batches": [],
                "day_statuses": {},
            },
        )
        if sc.course and sc.course.code not in entry["courses"]:
            entry["courses"].append(sc.course.code)
        if sc.center and sc.center.name not in entry["centers"]:
            entry["centers"].append(sc.center.name)
        if sc.batch and sc.batch.name not in entry["batches"]:
            entry["batches"].append(sc.batch.name)

    if not student_map:
        return []

    att_qs = Attendance.objects.filter(
        student_course_id__in=sc_ids,
        date__year=year,
        date__month=month,
    ).values_list("student_course__student_id", "date", "status")

    for st_id, att_date, status in att_qs:
        entry = student_map.get(st_id)
        if entry is not None:
            entry["day_statuses"].setdefault(att_date, set()).add(status)

    sent_map = get_monthly_attendance_log_map(year, month)
    month_label = f"{month_name[month]} {year}"
    rows = []

    for st_id, entry in student_map.items():
        student = entry["student"]
        present_days = 0
        late_days = 0
        absent_days = 0
        leave_days = 0
        holiday_days = 0

        for statuses in entry["day_statuses"].values():
            if Attendance.Status.PRESENT in statuses or Attendance.Status.LATE in statuses:
                present_days += 1
                if Attendance.Status.LATE in statuses and Attendance.Status.PRESENT not in statuses:
                    late_days += 1
            elif Attendance.Status.ABSENT in statuses:
                absent_days += 1
            elif Attendance.Status.LEAVE in statuses:
                leave_days += 1
            elif Attendance.Status.HOLIDAY in statuses:
                holiday_days += 1

        total_days = present_days + absent_days + leave_days
        attendance_pct = round((present_days / total_days) * 100) if total_days > 0 else 0
        is_low = total_days > 0 and attendance_pct < 75
        last_sent = sent_map.get(st_id)
        guardian_phone_norm = normalize_phone(student.guardian_mobile)

        if only_low and not is_low:
            continue
        if only_unsent and last_sent is not None:
            continue

        rows.append({
            "student": student,
            "student_id": st_id,
            "courses_display": ", ".join(entry["courses"]) or "—",
            "center_display": ", ".join(entry["centers"]) or "—",
            "batch_display": ", ".join(entry["batches"]) or "—",
            "guardian_name": (student.guardian_name or "").strip() or "Parent",
            "guardian_mobile": (student.guardian_mobile or "").strip(),
            "has_guardian_phone": bool(guardian_phone_norm),
            "present_days": present_days,
            "late_days": late_days,
            "absent_days": absent_days,
            "leave_days": leave_days,
            "holiday_days": holiday_days,
            "total_days": total_days,
            "attendance_pct": attendance_pct,
            "is_low": is_low,
            "month_label": month_label,
            "last_sent": last_sent,
        })

    rows.sort(key=lambda r: (r["total_days"] == 0, r["attendance_pct"], r["student"].name.lower()))
    return rows


def send_monthly_attendance_to_parent(
    student: Student,
    *,
    year: int,
    month: int,
    sent_by=None,
    row_data: dict = None,
) -> dict:
    """
    Sends MONTHLY_ATTENDANCE_PARENT to `student.guardian_mobile`.
    Works in both free `wa_me` mode and `meta_cloud_api` mode.
    """
    if not student:
        return {"ok": False, "error": "Invalid student."}

    guardian_phone = normalize_phone(student.guardian_mobile)
    if not guardian_phone:
        return {
            "ok": False,
            "error": f"{student.name} has no Guardian/Parent mobile number saved.",
        }

    ensure_default_templates()
    tpl = WhatsAppTemplate.objects.filter(
        event_code="MONTHLY_ATTENDANCE_PARENT", is_active=True
    ).first()
    if not tpl:
        return {"ok": False, "error": "MONTHLY_ATTENDANCE_PARENT template is missing or inactive."}

    if row_data is None:
        all_rows = get_monthly_parent_attendance_rows(year, month)
        row_data = next((r for r in all_rows if r["student_id"] == student.pk), None)

    if not row_data or row_data["total_days"] == 0:
        return {
            "ok": False,
            "error": f"No attendance records found for {student.name} in {month_name[month]} {year}.",
        }

    attendance_note = (
        "\nNote: Attendance is below 75%. Kindly encourage regular attendance.\n"
        if row_data["is_low"]
        else "\n"
    )
    guardian_name = row_data["guardian_name"]
    month_label = row_data["month_label"]
    ref_key = f"monthly_att:{student.pk}:{year}-{month:02d}"

    resolved = resolve_context_and_recipients(
        student_id=student.pk,
        extra={
            "guardian_name": guardian_name,
            "month_label": month_label,
            "present_days": str(row_data["present_days"]),
            "late_days": str(row_data["late_days"]),
            "absent_days": str(row_data["absent_days"]),
            "leave_days": str(row_data["leave_days"]),
            "total_days": str(row_data["total_days"]),
            "attendance_pct": str(row_data["attendance_pct"]),
            "attendance_note": attendance_note,
        },
    )
    body = render_template_body(tpl.body, resolved["context"])

    return dispatch_whatsapp(
        event_code=tpl.event_code,
        recipient_phone=guardian_phone,
        recipient_name=f"{guardian_name} (Parent of {student.name})",
        recipient_type=RecipientType.GUARDIAN,
        message_text=body,
        sent_by=sent_by,
        template=tpl,
        student=student,
        reference_key=ref_key,
        template_context=resolved["context"],
    )


def auto_send_monthly_parent_attendance(
    year: int,
    month: int,
    *,
    sent_by=None,
    skip_already_sent: bool = True,
    force: bool = False,
) -> dict:
    """
    Bulk monthly parent attendance dispatcher (Meta Cloud API mode).
    """
    summary = {
        "sent": 0,
        "skipped_already_sent": 0,
        "skipped_no_phone": 0,
        "skipped_no_attendance": 0,
        "failed": 0,
    }

    if get_provider() != "meta_cloud_api":
        return summary
    if not force and not getattr(settings, "WHATSAPP_AUTO_SEND_MONTHLY_ATTENDANCE", False):
        return summary

    rows = get_monthly_parent_attendance_rows(year, month)
    for row in rows:
        if row["total_days"] == 0:
            summary["skipped_no_attendance"] += 1
            continue
        if skip_already_sent and row["last_sent"] is not None:
            summary["skipped_already_sent"] += 1
            continue
        if not row["has_guardian_phone"]:
            summary["skipped_no_phone"] += 1
            continue

        res = send_monthly_attendance_to_parent(
            row["student"],
            year=year,
            month=month,
            sent_by=sent_by,
            row_data=row,
        )
        if res.get("ok"):
            summary["sent"] += 1
        else:
            summary["failed"] += 1

    return summary


def _format_batch_with_timing(batch_obj) -> tuple[str, str]:
    """Returns ('Batch Name (06:00 PM–07:00 PM)', '06:00 PM–07:00 PM') without empty parentheses."""
    if not batch_obj:
        return "Unassigned", ""
    start = getattr(batch_obj, "start_time", None)
    end = getattr(batch_obj, "end_time", None)
    if start and end:
        timing = f"{start.strftime('%I:%M %p')}–{end.strftime('%I:%M %p')}"
        return f"{batch_obj.name} ({timing})", timing
    return batch_obj.name, ""


def get_batch_transfer_log_map(transfer_ids) -> dict:
    """
    Returns {(transfer_id, recipient_type): latest WhatsAppLog} for Student,
    Guardian, and New Trainer transfer notifications in a single query.
    """
    ids = [int(i) for i in transfer_ids if i]
    if not ids:
        return {}

    ref_keys = []
    for tid in ids:
        ref_keys.append(f"batch_transfer:{tid}:{RecipientType.STUDENT}")
        ref_keys.append(f"batch_transfer:{tid}:{RecipientType.GUARDIAN}")
        ref_keys.append(f"batch_transfer:{tid}:{RecipientType.TRAINER}")

    logs = (
        WhatsAppLog.objects.filter(
            event_code__in=("BATCH_TRANSFER_APPROVED", "BATCH_TRANSFER_NEW_TRAINER"),
            reference_key__in=ref_keys,
            status__in=SUCCESS_LOG_STATUSES,
        )
        .select_related("sent_by")
        .order_by("-sent_at")
    )

    log_map = {}
    for log in logs:
        parts = (log.reference_key or "").split(":")
        if len(parts) == 3 and parts[1].isdigit():
            key = (int(parts[1]), parts[2])
            if key not in log_map:
                log_map[key] = log
    return log_map


def send_batch_transfer_approved_whatsapp(
    transfer_req,
    *,
    recipient_type: str = RecipientType.STUDENT,
    sent_by=None,
) -> dict:
    """
    Sends WhatsApp notification for an APPROVED BatchTransferRequest to:
    - STUDENT / GUARDIAN: uses BATCH_TRANSFER_APPROVED template
    - TRAINER: uses BATCH_TRANSFER_NEW_TRAINER template to notify the receiving trainer
    """
    if not transfer_req or transfer_req.status != "APPROVED":
        return {"ok": False, "error": "WhatsApp notification can only be sent for approved transfers."}

    if recipient_type not in (RecipientType.STUDENT, RecipientType.GUARDIAN, RecipientType.TRAINER):
        return {"ok": False, "error": "Invalid recipient type."}

    sc = transfer_req.student_course
    student = sc.student
    target_user = None

    if recipient_type == RecipientType.TRAINER:
        trainer = transfer_req.to_trainer
        if not trainer:
            return {"ok": False, "error": "No receiving trainer is assigned to this transfer."}
        raw_phone = get_user_phone(trainer)
        if not normalize_phone(raw_phone):
            return {
                "ok": False,
                "error": f"{get_user_display_name(trainer)} has no mobile number saved in Employee profile.",
            }
        recipient_name = get_user_display_name(trainer)
        target_user = trainer
        event_code = "BATCH_TRANSFER_NEW_TRAINER"

    elif recipient_type == RecipientType.GUARDIAN:
        raw_phone = student.guardian_mobile
        if not normalize_phone(raw_phone):
            return {"ok": False, "error": f"{student.name} has no Guardian/Parent mobile number saved."}
        guardian_name = (student.guardian_name or "").strip() or "Parent"
        recipient_name = f"{guardian_name} (Parent of {student.name})"
        event_code = "BATCH_TRANSFER_APPROVED"

    else:
        raw_phone = student.mobile_no
        if not normalize_phone(raw_phone):
            return {"ok": False, "error": f"{student.name} has no valid mobile number saved."}
        recipient_name = student.name
        event_code = "BATCH_TRANSFER_APPROVED"

    ensure_default_templates()
    tpl = WhatsAppTemplate.objects.filter(event_code=event_code, is_active=True).first()
    if not tpl:
        return {"ok": False, "error": f"{event_code} template is missing or inactive."}

    from_batch_display, _ = _format_batch_with_timing(transfer_req.from_batch)
    to_batch_display, to_timing = _format_batch_with_timing(transfer_req.to_batch)
    trainer_name = (
        get_user_display_name(transfer_req.to_trainer)
        if transfer_req.to_trainer
        else "To be assigned"
    )
    effective_date = (
        timezone.localtime(transfer_req.reviewed_at).strftime("%d %b %Y")
        if transfer_req.reviewed_at
        else timezone.localdate().strftime("%d %b %Y")
    )

    resolved = resolve_context_and_recipients(
        student_id=student.pk,
        extra={
            "courses": sc.course.name,
            "student_mobile": student.mobile_no or "—",
            "from_center": transfer_req.from_center.name if transfer_req.from_center else "Unassigned",
            "from_batch": from_batch_display,
            "to_center": transfer_req.to_center.name,
            "to_batch": to_batch_display,
            "to_batch_timing": to_timing or "As scheduled",
            "trainer_name": trainer_name,
            "employee_name": trainer_name,
            "center_name": transfer_req.to_center.name,
            "date": effective_date,
        },
    )
    body = render_template_body(tpl.body, resolved["context"])

    return dispatch_whatsapp(
        event_code=tpl.event_code,
        recipient_phone=raw_phone,
        recipient_name=recipient_name,
        recipient_type=recipient_type,
        message_text=body,
        sent_by=sent_by,
        template=tpl,
        student=student,
        target_user=target_user,
        reference_key=f"batch_transfer:{transfer_req.pk}:{recipient_type}",
        template_context=resolved["context"],
    )


def get_enquiry_whatsapp_log_map(enquiry_ids) -> dict:
    """
    Returns {(enquiry_id, target_key): latest WhatsAppLog} in a single query.
    target_key is 'ENQUIRY' or 'TELECALLER'.
    """
    ids = [int(i) for i in enquiry_ids if i]
    if not ids:
        return {}

    ref_keys = []
    for eid in ids:
        ref_keys.append(f"enquiry:{eid}:ENQUIRY")
        ref_keys.append(f"enquiry:{eid}:TELECALLER")

    logs = (
        WhatsAppLog.objects.filter(
            event_code__in=("ENQUIRY_INFO", "ENQUIRY_TELECALLER_UPDATE"),
            reference_key__in=ref_keys,
            status__in=SUCCESS_LOG_STATUSES,
        )
        .select_related("sent_by", "target_user")
        .order_by("-sent_at")
    )

    log_map = {}
    for log in logs:
        parts = (log.reference_key or "").split(":")
        if len(parts) == 3 and parts[1].isdigit():
            key = (int(parts[1]), parts[2])
            if key not in log_map:
                log_map[key] = log
    return log_map


def send_enquiry_info_whatsapp(enquiry, *, sent_by=None) -> dict:
    """
    Sends ENQUIRY_INFO message directly to the enquiry lead (`enquiry.mobile_no`).
    Works in both free `wa_me` mode and 1-click `meta_cloud_api` mode.
    """
    if not enquiry:
        return {"ok": False, "error": "Invalid enquiry."}

    lead_phone = normalize_phone(enquiry.mobile_no)
    if not lead_phone:
        return {"ok": False, "error": f"{enquiry.name} has no valid mobile number."}

    ensure_default_templates()
    tpl = WhatsAppTemplate.objects.filter(event_code="ENQUIRY_INFO", is_active=True).first()
    if not tpl:
        return {"ok": False, "error": "ENQUIRY_INFO template is missing or inactive."}

    institute_name = getattr(settings, "WHATSAPP_INSTITUTE_NAME", "Matrix Computer Education")
    courses_list = [c.name for c in enquiry.interested_courses.all()]
    courses_str = ", ".join(courses_list) or "Computer & IT Courses"
    center_name = enquiry.preferred_center.name if enquiry.preferred_center else institute_name
    batch_display, _ = _format_batch_with_timing(enquiry.preferred_batch)
    preferred_batch = batch_display if enquiry.preferred_batch else "Flexible / To be discussed"

    counsellor = enquiry.assigned_counsellor or sent_by
    counsellor_name = get_user_display_name(counsellor) or "our counseling desk"
    raw_c_phone = get_user_phone(counsellor) if counsellor else ""
    counsellor_phone = f" ({raw_c_phone})" if raw_c_phone else ""

    context = {
        "institute_name": institute_name,
        "date": timezone.localdate().strftime("%d %b %Y"),
        "enquiry_name": enquiry.name,
        "recipient_name": enquiry.name,
        "courses": courses_str,
        "center_name": center_name,
        "preferred_batch": preferred_batch,
        "counsellor_name": counsellor_name,
        "counsellor_phone": counsellor_phone,
    }
    body = render_template_body(tpl.body, context)

    return dispatch_whatsapp(
        event_code=tpl.event_code,
        recipient_phone=lead_phone,
        recipient_name=enquiry.name,
        recipient_type=RecipientType.ENQUIRY,
        message_text=body,
        sent_by=sent_by,
        template=tpl,
        reference_key=f"enquiry:{enquiry.pk}:ENQUIRY",
        template_context=context,
    )


def send_enquiry_telecaller_update_whatsapp(
    enquiry,
    *,
    telecaller=None,
    sent_by=None,
    custom_note: str = "",
) -> dict:
    """
    Sends ENQUIRY_TELECALLER_UPDATE message to the assigned TeleCaller
    (or an explicitly chosen active TeleCaller when none is assigned).
    """
    if not enquiry:
        return {"ok": False, "error": "Invalid enquiry."}

    target_tc = telecaller or enquiry.assigned_telecaller
    if not target_tc:
        return {"ok": False, "error": "No TeleCaller assigned. Please select an active TeleCaller."}

    tc_phone = normalize_phone(get_user_phone(target_tc))
    tc_name = get_user_display_name(target_tc)
    if not tc_phone:
        return {
            "ok": False,
            "error": f"{tc_name} has no mobile number saved in their Employee profile.",
        }

    ensure_default_templates()
    tpl = WhatsAppTemplate.objects.filter(
        event_code="ENQUIRY_TELECALLER_UPDATE", is_active=True
    ).first()
    if not tpl:
        return {"ok": False, "error": "ENQUIRY_TELECALLER_UPDATE template is missing or inactive."}

    institute_name = getattr(settings, "WHATSAPP_INSTITUTE_NAME", "Matrix Computer Education")
    courses_str = ", ".join(c.name for c in enquiry.interested_courses.all()) or "Not specified"
    next_followup = (
        timezone.localtime(enquiry.next_followup_at).strftime("%d %b %Y, %I:%M %p")
        if enquiry.next_followup_at
        else "Not scheduled"
    )

    last_log = enquiry.followup_logs.order_by("-created_at").first()
    if last_log:
        remarks_bit = f" — {last_log.remarks.strip()}" if last_log.remarks else ""
        last_call_summary = f"{last_log.get_call_outcome_display()} ({timezone.localtime(last_log.created_at).strftime('%d %b')}){remarks_bit}"
    else:
        last_call_summary = "No calls logged yet"

    clean_note = (custom_note or "").strip()
    note_line = f"Note: {clean_note}\n" if clean_note else ""
    requester_name = get_user_display_name(sent_by) if sent_by else f"{institute_name} Desk"

    context = {
        "institute_name": institute_name,
        "date": timezone.localdate().strftime("%d %b %Y"),
        "telecaller_name": tc_name,
        "employee_name": tc_name,
        "recipient_name": tc_name,
        "enquiry_name": enquiry.name,
        "enquiry_mobile": enquiry.mobile_no,
        "courses": courses_str,
        "enquiry_status": enquiry.get_status_display(),
        "next_followup": next_followup,
        "last_call_summary": last_call_summary,
        "requested_by_name": requester_name,
        "custom_note": note_line,
    }
    body = render_template_body(tpl.body, context)

    return dispatch_whatsapp(
        event_code=tpl.event_code,
        recipient_phone=tc_phone,
        recipient_name=tc_name,
        recipient_type=RecipientType.TELECALLER,
        message_text=body,
        sent_by=sent_by,
        template=tpl,
        target_user=target_tc,
        reference_key=f"enquiry:{enquiry.pk}:TELECALLER",
        template_context=context,
    )

def _ist_day_bounds(target_date=None):
    """Returns timezone-aware (start_of_day, end_of_day) for target_date in active TIME_ZONE."""
    target_date = target_date or timezone.localdate()
    tz = timezone.get_current_timezone()
    day_start = timezone.make_aware(datetime.combine(target_date, time.min), tz)
    day_end = timezone.make_aware(datetime.combine(target_date, time.max), tz)
    return day_start, day_end


def get_telecaller_update_sent_today_ids(enquiry_ids, target_date=None) -> set[int]:
    """
    Returns enquiry IDs that already received a successful ENQUIRY_TELECALLER_UPDATE
    on `target_date` (prevents same-day duplicate pings if manually/auto sent earlier).
    """
    ids = [int(i) for i in enquiry_ids if i]
    if not ids:
        return set()

    day_start, day_end = _ist_day_bounds(target_date)
    ref_keys = [f"enquiry:{eid}:TELECALLER" for eid in ids]
    matched_keys = WhatsAppLog.objects.filter(
        event_code="ENQUIRY_TELECALLER_UPDATE",
        reference_key__in=ref_keys,
        status__in=SUCCESS_LOG_STATUSES,
        sent_at__range=(day_start, day_end),
    ).values_list("reference_key", flat=True)

    sent_ids = set()
    for rk in matched_keys:
        parts = (rk or "").split(":")
        if len(parts) == 3 and parts[1].isdigit():
            sent_ids.add(int(parts[1]))
    return sent_ids


def get_due_enquiry_followups_queryset(
    now=None,
    *,
    lead_minutes: int = 5,
    include_already_reminded: bool = False,
):
    """
    Returns active Enquiries assigned to an active TeleCaller whose `next_followup_at`
    is due now (or within `lead_minutes` from now) and has not been reminded yet.
    """
    from enquiries.models import Enquiry

    now = now or timezone.now()
    cutoff = now + timedelta(minutes=max(lead_minutes, 0))

    qs = (
        Enquiry.objects.filter(
            assigned_telecaller__isnull=False,
            assigned_telecaller__is_active=True,
            next_followup_at__isnull=False,
            next_followup_at__lte=cutoff,
        )
        .exclude(status__in=[Enquiry.Status.CONVERTED, Enquiry.Status.NOT_INTERESTED])
        .select_related("assigned_telecaller", "assigned_telecaller__employee_profile")
        .prefetch_related("interested_courses")
        .order_by("next_followup_at", "pk")
    )
    if not include_already_reminded:
        qs = qs.filter(followup_reminder_sent=False)
    return qs


def auto_send_enquiry_telecaller_assigned(
    enquiry,
    *,
    sent_by=None,
    is_reassignment: bool = False,
    force: bool = False,
) -> dict | None:
    """
    Instant silent auto-send when an Enquiry is newly assigned or reassigned to a TeleCaller.
    Runs ONLY when WHATSAPP_PROVIDER=meta_cloud_api AND
    WHATSAPP_AUTO_SEND_ENQUIRY_TELECALLER_UPDATE=True (unless force=True).
    """
    from enquiries.models import Enquiry

    if get_provider() != "meta_cloud_api":
        return None
    if not force and not getattr(settings, "WHATSAPP_AUTO_SEND_ENQUIRY_TELECALLER_UPDATE", False):
        return None
    if not enquiry or not enquiry.assigned_telecaller_id:
        return None
    if not enquiry.assigned_telecaller.is_active:
        return None
    if enquiry.status in (Enquiry.Status.CONVERTED, Enquiry.Status.NOT_INTERESTED):
        return None
    if not normalize_phone(get_user_phone(enquiry.assigned_telecaller)):
        return None

    note = (
        "Lead reassigned to you — please follow up and log the call update in MIS."
        if is_reassignment
        else "New lead assigned to you — please make the initial call and log the outcome in MIS."
    )
    return send_enquiry_telecaller_update_whatsapp(
        enquiry,
        telecaller=enquiry.assigned_telecaller,
        sent_by=sent_by,
        custom_note=note,
    )


def auto_send_due_enquiry_telecaller_updates(
    now=None,
    *,
    lead_minutes: int = 5,
    sent_by=None,
    include_already_reminded: bool = False,
    force: bool = False,
) -> dict:
    """
    Exact-time background dispatcher for due/overdue enquiry follow-ups.
    Meant to be triggered every 5–10 minutes during institute hours.
    """
    from enquiries.models import Enquiry

    now = now or timezone.now()
    local_now = timezone.localtime(now)
    summary = {
        "sent": 0,
        "skipped_already_sent": 0,
        "skipped_no_phone": 0,
        "failed": 0,
        "results": [],
    }

    # Skip Sundays (remove these 2 lines if TeleCallers work on Sundays)
    # Skip Sundays only for automatic background cron runs
    if not force and local_now.weekday() == 6:
        return summary

    if get_provider() != "meta_cloud_api":
        return summary
    if not force and not getattr(settings, "WHATSAPP_AUTO_SEND_ENQUIRY_TELECALLER_UPDATE", False):
        return summary

    enquiries = list(
        get_due_enquiry_followups_queryset(
            now,
            lead_minutes=lead_minutes,
            include_already_reminded=include_already_reminded,
        )
    )

    for enquiry in enquiries:
        tc = enquiry.assigned_telecaller
        if not normalize_phone(get_user_phone(tc)):
            summary["skipped_no_phone"] += 1
            continue

        # Atomic lock prevents double-send if two cron runs ever overlap
        if not include_already_reminded:
            claimed = Enquiry.objects.filter(
                pk=enquiry.pk,
                followup_reminder_sent=False,
            ).update(followup_reminder_sent=True, updated_at=now)
            if not claimed:
                summary["skipped_already_sent"] += 1
                continue

        due_local = timezone.localtime(enquiry.next_followup_at)
        is_overdue = due_local < local_now - timedelta(minutes=15)
        note = (
            f"Overdue follow-up (scheduled for {due_local.strftime('%d %b, %I:%M %p')}) — please call and update MIS."
            if is_overdue
            else f"Scheduled follow-up due at {due_local.strftime('%I:%M %p')} — please call and update MIS."
        )

        res = send_enquiry_telecaller_update_whatsapp(
            enquiry,
            telecaller=tc,
            sent_by=sent_by,
            custom_note=note,
        )
        summary["results"].append({"enquiry_id": enquiry.pk, "telecaller_id": tc.pk, **res})

        if res.get("ok"):
            if include_already_reminded and not enquiry.followup_reminder_sent:
                Enquiry.objects.filter(pk=enquiry.pk).update(
                    followup_reminder_sent=True, updated_at=now
                )
            summary["sent"] += 1
        else:
            # Release lock on Meta API failure so the next cron tick can retry
            if not include_already_reminded:
                Enquiry.objects.filter(pk=enquiry.pk).update(
                    followup_reminder_sent=False, updated_at=timezone.now()
                )
            summary["failed"] += 1

    return summary

def sync_meta_template_statuses():
    """
    Pull live template statuses from Meta Graph API and update local WhatsAppTemplate rows.
    Returns a summary dict with counts or raises ValueError / RuntimeError on failure.
    """
    waba_id = getattr(settings, "WHATSAPP_META_WABA_ID", "").strip()
    access_token = getattr(settings, "WHATSAPP_META_ACCESS_TOKEN", "").strip()
    api_version = getattr(settings, "WHATSAPP_META_API_VERSION", "v27.0").strip() or "v27.0"

    if not waba_id:
        raise ValueError("WHATSAPP_META_WABA_ID is not configured.")
    if not access_token:
        raise ValueError("WHATSAPP_META_ACCESS_TOKEN is not configured.")

    url = f"https://graph.facebook.com/{api_version}/{waba_id}/message_templates"
    params = {
        "fields": "name,language,category,status,rejected_reason",
        "limit": 100,
    }
    headers = {"Authorization": f"Bearer {access_token}"}

    meta_items = []
    while url:
        resp = requests.get(url, headers=headers, params=params, timeout=15)
        data = resp.json() if resp.content else {}
        if resp.status_code >= 400:
            err = data.get("error", {})
            code = err.get("code", resp.status_code)
            msg = err.get("message", "Unknown Meta API error")
            raise RuntimeError(f"Meta API [{code}]: {msg}")

        meta_items.extend(data.get("data", []))
        url = data.get("paging", {}).get("next")
        params = None  # `next` URL already includes query params

    # Index by exact (name, language) and also by name alone to detect language mismatches
    by_exact = {}
    by_name = {}
    for item in meta_items:
        name = (item.get("name") or "").strip()
        lang = (item.get("language") or "").strip()
        if not name:
            continue
        by_exact[(name, lang)] = item
        by_name.setdefault(name, []).append(item)

    now = timezone.now()
    summary = {
        "total_mapped": 0,
        "approved": 0,
        "pending": 0,
        "rejected": 0,
        "mismatch": 0,
        "not_found": 0,
        "marketing_reclassified": 0,
    }

    templates = WhatsAppTemplate.objects.all()
    to_update = []

    for tpl in templates:
        meta_name = (tpl.meta_template_name or "").strip()
        if not meta_name:
            # Free-form / unmapped template (e.g., GENERAL_NOTICE)
            continue

        summary["total_mapped"] += 1
        lang_code = (tpl.meta_language_code or "en").strip() or "en"
        matched = by_exact.get((meta_name, lang_code))

        if matched:
            status = (matched.get("status") or "").upper()
            category = (matched.get("category") or "").upper()
            reason = matched.get("rejected_reason") or ""
            if reason == "NONE":
                reason = ""

            tpl.meta_status = status
            tpl.meta_category = category
            tpl.meta_rejected_reason = reason[:255]
            tpl.meta_status_synced_at = now

            if status == "APPROVED":
                summary["approved"] += 1
            elif status in ("PENDING", "IN_APPEAL"):
                summary["pending"] += 1
            elif status in ("REJECTED", "PAUSED", "DISABLED"):
                summary["rejected"] += 1

            if category == "MARKETING":
                summary["marketing_reclassified"] += 1

        elif meta_name in by_name:
            # Template exists in Meta, but under a different language code (e.g. en_US vs en)
            available = ", ".join(
                f"{m.get('language')} ({m.get('status')})" for m in by_name[meta_name]
            )
            tpl.meta_status = "LANG_MISMATCH"
            tpl.meta_category = (by_name[meta_name][0].get("category") or "").upper()
            tpl.meta_rejected_reason = f"MIS expects '{lang_code}', Meta has: {available}"[:255]
            tpl.meta_status_synced_at = now
            summary["mismatch"] += 1

        else:
            tpl.meta_status = "NOT_FOUND"
            tpl.meta_category = ""
            tpl.meta_rejected_reason = "Not found in active Meta WABA"
            tpl.meta_status_synced_at = now
            summary["not_found"] += 1

        to_update.append(tpl)

    if to_update:
        WhatsAppTemplate.objects.bulk_update(
            to_update,
            [
                "meta_status",
                "meta_category",
                "meta_rejected_reason",
                "meta_status_synced_at",
            ],
        )

    return summary

def send_website_enquiry_manager_alert(
    enquiry,
    *,
    site_settings=None,
    trigger_label: str = "Website Enquiry",
    requested_course_name: str = "",
) -> dict | None:
    """
    Silently sends a WhatsApp Cloud API alert to the configured Manager whenever
    a student/parent submits a public enquiry or unlocks a course syllabus PDF.
    """
    if get_provider() != "meta_cloud_api":
        return None
    if not getattr(settings, "WHATSAPP_AUTO_SEND_WEBSITE_ENQUIRY_ALERT", False):
        return None
    if not enquiry:
        return None

    if site_settings is not None and not getattr(site_settings, "send_whatsapp_alert_to_manager", True):
        return None

    target_manager = getattr(site_settings, "alert_manager", None) if site_settings else None
    raw_phone = get_user_phone(target_manager) if target_manager else ""

    if not normalize_phone(raw_phone) and site_settings:
        raw_phone = getattr(site_settings, "fallback_manager_whatsapp", "") or ""

    if not normalize_phone(raw_phone):
        fallback_mgr = (
            User.objects.filter(groups__name=RoleChoices.MANAGER, is_active=True)
            .select_related("employee_profile")
            .order_by("pk")
            .first()
        )
        if fallback_mgr:
            target_manager = fallback_mgr
            raw_phone = get_user_phone(fallback_mgr)

    mgr_phone = normalize_phone(raw_phone)
    if not mgr_phone:
        return None

    mgr_name = get_user_display_name(target_manager) if target_manager else "Manager"
    institute_name = getattr(settings, "WHATSAPP_INSTITUTE_NAME", "Matrix Computer Education")

    courses_str = (
        requested_course_name.strip()
        or ", ".join(c.name for c in enquiry.interested_courses.all())
        or "General Counselling"
    )
    center_name = enquiry.preferred_center.name if enquiry.preferred_center else "Any Center"
    clean_note = (enquiry.notes or "").strip().splitlines()[-1] if enquiry.notes else "—"

    context = {
        "institute_name": institute_name,
        "manager_name": mgr_name,
        "trigger_label": trigger_label,
        "enquiry_name": enquiry.name,
        "enquiry_mobile": enquiry.mobile_no,
        "courses": courses_str,
        "center_name": center_name,
        "notes": clean_note[:250],
        "date": timezone.localtime().strftime("%d %b %Y, %I:%M %p"),
    }

    ensure_default_templates()
    tpl = WhatsAppTemplate.objects.filter(
        event_code="WEBSITE_ENQUIRY_ALERT", is_active=True
    ).first()

    if tpl:
        body = render_template_body(tpl.body, context)
    else:
        body = (
            f"New {trigger_label} on {institute_name} Website\n"
            f"Name: {context['enquiry_name']}\n"
            f"Mobile: {context['enquiry_mobile']}\n"
            f"Course: {context['courses']}\n"
            f"Center: {context['center_name']}\n"
            f"Time: {context['date']}"
        )

    return dispatch_whatsapp(
        event_code="WEBSITE_ENQUIRY_ALERT",
        recipient_phone=mgr_phone,
        recipient_name=mgr_name,
        recipient_type=RecipientType.MANAGER,
        message_text=body,
        sent_by=None,
        template=tpl,
        target_user=target_manager,
        reference_key=f"web_enquiry:{enquiry.pk}:{timezone.localdate().isoformat()}",
        template_context=context,
    )