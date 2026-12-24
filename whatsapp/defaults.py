from accounts.models import RoleChoices
from .models import RecipientType, WhatsAppTemplate

ALL_STAFF_ROLES = [
    RoleChoices.MANAGER,
    RoleChoices.COUNSELLOR,
    RoleChoices.TELECALLER,
    RoleChoices.TRAINER,
    RoleChoices.BATCH_MANAGER,
    RoleChoices.COURSE_MANAGER,
    RoleChoices.EXAM_MANAGER,
]

DEFAULT_TEMPLATES = [
    {
        "event_code": "FEE_OVERDUE",
        "title": "Overdue Fee Reminder",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.STUDENT,
        "allowed_sender_roles": [RoleChoices.MANAGER, RoleChoices.COUNSELLOR],
        "allowed_recipient_types": [RecipientType.STUDENT, RecipientType.GUARDIAN, RecipientType.COUNSELLOR, RecipientType.MANAGER],
        "available_variables": [
            "student_name", "amount", "due_date", "days_overdue",
            "remaining_fee", "counsellor_name", "institute_name",
        ],
        "body": (
            "Hello {student_name},\n\n"
            "This is a gentle reminder from {institute_name} that your fee installment of "
            "₹{amount} was due on {due_date} ({days_overdue} day(s) overdue).\n"
            "Total remaining balance: ₹{remaining_fee}.\n\n"
            "Kindly clear the pending installment at the earliest. "
            "For any help, contact {counsellor_name}."
        ),
    },
    {
        "event_code": "FEE_RECEIPT",
        "title": "Fee Payment Receipt Confirmation",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.STUDENT,
        "allowed_sender_roles": [RoleChoices.MANAGER, RoleChoices.COUNSELLOR],
        "allowed_recipient_types": [RecipientType.STUDENT, RecipientType.GUARDIAN],
        "available_variables": ["student_name", "amount", "receipt_no", "payment_mode", "remaining_fee", "institute_name"],
        "body": (
            "Thank you, {student_name}!\n"
            "We have received ₹{amount} via {payment_mode} (Receipt: {receipt_no}).\n"
            "Remaining balance: ₹{remaining_fee}.\n"
            "— {institute_name}"
        ),
    },
    {
        "event_code": "ADMISSION_WELCOME",
        "title": "New Admission Welcome",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.STUDENT,
        "allowed_sender_roles": [RoleChoices.MANAGER, RoleChoices.COUNSELLOR],
        "allowed_recipient_types": [RecipientType.STUDENT, RecipientType.GUARDIAN],
        "available_variables": ["student_name", "courses", "center_name", "joining_date", "institute_name"],
        "body": (
            "Welcome to {institute_name}, {student_name}!\n"
            "Your admission for {courses} is confirmed from {joining_date} ({center_name}).\n"
            "Wishing you a great learning journey ahead."
        ),
    },
    {
        "event_code": "STUDENT_ABSENT",
        "title": "Student Absent Alert",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.GUARDIAN,
        "allowed_sender_roles": [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.TRAINER, RoleChoices.COUNSELLOR],
        "allowed_recipient_types": [RecipientType.GUARDIAN, RecipientType.STUDENT, RecipientType.COUNSELLOR],
        "available_variables": ["student_name", "date", "courses", "institute_name"],
        "body": (
            "Dear Parent / {student_name},\n"
            "{student_name} was marked ABSENT on {date} for {courses} at {institute_name}.\n"
            "Please inform the center in advance in case of leave."
        ),
    },
    {
        "event_code": "STUDENT_LATE",
        "title": "Student Late Arrival Alert",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.GUARDIAN,
        "allowed_sender_roles": [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.TRAINER],
        "allowed_recipient_types": [RecipientType.GUARDIAN, RecipientType.STUDENT],
        "available_variables": ["student_name", "date", "courses", "remarks", "institute_name"],
        "body": (
            "Hello,\n"
            "{student_name} arrived LATE for class on {date} ({courses}) at {institute_name}.\n"
            "Note: {remarks}\n"
            "Kindly ensure punctual attendance."
        ),
    },
    {
        "event_code": "STAFF_LATE_ALERT",
        "title": "Staff Late Attendance Alert",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.STAFF,
        "allowed_sender_roles": [RoleChoices.MANAGER],
        "allowed_recipient_types": [RecipientType.STAFF, RecipientType.TRAINER, RecipientType.COUNSELLOR, RecipientType.MANAGER],
        "available_variables": [
            "employee_name", "date", "in_time", "late_display",
            "center_name", "monthly_late_total", "institute_name",
        ],
        "body": (
            "Hi {employee_name},\n"
            "Your check-in on {date} at {center_name} was recorded at {in_time} "
            "({late_display} late beyond the 10-minute grace period).\n"
            "Total late time this month: {monthly_late_total}.\n"
            "Please ensure timely punch-in for upcoming shifts. — {institute_name}"
        ),
    },
    {
        "event_code": "UNMARKED_ATTENDANCE_NUDGE",
        "title": "Trainer Unmarked Attendance Nudge",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.TRAINER,
        "allowed_sender_roles": [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER],
        "allowed_recipient_types": [RecipientType.TRAINER, RecipientType.BATCH_MANAGER, RecipientType.MANAGER],
        "available_variables": ["employee_name", "unmarked_count", "date", "institute_name"],
        "body": (
            "Hi {employee_name},\n"
            "Reminder from {institute_name}: {unmarked_count} active student slot(s) "
            "are still unmarked for today ({date}).\n"
            "Please complete Roll-Call before closing your shift."
        ),
    },
    {
        "event_code": "BATCH_TRAINER_ASSIGNED",
        "title": "Batch / Trainer Assignment Update",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.STUDENT,
        "allowed_sender_roles": [RoleChoices.MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.COURSE_MANAGER],
        "allowed_recipient_types": [RecipientType.STUDENT, RecipientType.TRAINER, RecipientType.BATCH_MANAGER],
        "available_variables": ["student_name", "courses", "center_name", "trainer_name", "institute_name"],
        "body": (
            "Hello {student_name},\n"
            "Your class schedule at {institute_name} ({center_name}) has been updated.\n"
            "Course: {courses} | Trainer: {trainer_name}."
        ),
    },
    {
        "event_code": "BATCH_TRANSFER_APPROVED",
        "title": "Batch / Center Transfer Approved",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.STUDENT,
        "allowed_sender_roles": [
            RoleChoices.MANAGER,
            RoleChoices.BATCH_MANAGER,
            RoleChoices.COUNSELLOR,
        ],
        "allowed_recipient_types": [
            RecipientType.STUDENT,
            RecipientType.GUARDIAN,
            RecipientType.TRAINER,
        ],
        "available_variables": [
            "student_name",
            "courses",
            "from_center",
            "from_batch",
            "to_center",
            "to_batch",
            "to_batch_timing",
            "trainer_name",
            "date",
            "institute_name",
        ],
        "body": (
            "Hello {student_name},\n\n"
            "Your Center / Batch transfer for {courses} at {institute_name} has been APPROVED.\n\n"
            "Previous: {from_center} ({from_batch})\n"
            "New Center: {to_center}\n"
            "New Batch: {to_batch}\n"
            "Trainer: {trainer_name}\n\n"
            "Please attend classes as per your updated schedule.\n"
            "— {institute_name}"
        ),
    },
    {
        "event_code": "BATCH_TRANSFER_NEW_TRAINER",
        "title": "New Student Transferred to Batch (Trainer)",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.TRAINER,
        "allowed_sender_roles": [
            RoleChoices.MANAGER,
            RoleChoices.BATCH_MANAGER,
            RoleChoices.COUNSELLOR,
        ],
        "allowed_recipient_types": [
            RecipientType.TRAINER,
            RecipientType.MANAGER,
        ],
        "available_variables": [
            "trainer_name",
            "student_name",
            "student_mobile",
            "courses",
            "from_center",
            "from_batch",
            "to_center",
            "to_batch",
            "to_batch_timing",
            "date",
            "institute_name",
        ],
        "body": (
            "Hi {trainer_name},\n\n"
            "A student has been transferred into your batch at {institute_name} (effective {date}):\n\n"
            "Student: {student_name} ({student_mobile})\n"
            "Course: {courses}\n"
            "Center: {to_center}\n"
            "Batch: {to_batch}\n"
            "Previous: {from_center} ({from_batch})\n\n"
            "Please include them in your daily roll-call.\n"
            "— {institute_name}"
        ),
    },
    {
        "event_code": "COURSE_EXTENSION_ALERT",
        "title": "Course Duration / Extension Notice",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.COURSE_MANAGER,
        "allowed_sender_roles": [RoleChoices.MANAGER, RoleChoices.COURSE_MANAGER, RoleChoices.BATCH_MANAGER, RoleChoices.TRAINER],
        "allowed_recipient_types": [RecipientType.COURSE_MANAGER, RecipientType.MANAGER, RecipientType.TRAINER, RecipientType.STUDENT],
        "available_variables": ["student_name", "courses", "institute_name"],
        "body": (
            "Course Duration Update ({institute_name}):\n"
            "Student: {student_name} | Course: {courses}.\n"
            "Please review the updated completion timeline in the MIS."
        ),
    },
    {
        "event_code": "EXAM_CASH_HANDOVER_REMINDER",
        "title": "Trainer ₹250 Exam Cash Handover Reminder",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.TRAINER,
        "allowed_sender_roles": [RoleChoices.MANAGER],
        "allowed_recipient_types": [RecipientType.TRAINER, RecipientType.MANAGER],
        "available_variables": ["employee_name", "amount", "date", "institute_name"],
        "body": (
            "Hi {employee_name},\n"
            "Reminder from {institute_name} ({date}): ₹{amount} in collected exam fees "
            "is pending handover to the Manager desk. Kindly settle at the end of your shift."
        ),
    },
    {
        "event_code": "CERTIFICATE_READY",
        "title": "Certificate Ready for Pickup",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.STUDENT,
        "allowed_sender_roles": [RoleChoices.MANAGER, RoleChoices.EXAM_MANAGER, RoleChoices.COUNSELLOR, RoleChoices.TRAINER],
        "allowed_recipient_types": [RecipientType.STUDENT, RecipientType.GUARDIAN],
        "available_variables": ["student_name", "courses", "center_name", "institute_name"],
        "body": (
            "Congratulations {student_name}!\n"
            "Your certificate for {courses} is printed and ready for pickup at {center_name} ({institute_name})."
        ),
    },
    {
        "event_code": "MONTHLY_ATTENDANCE_PARENT",
        "title": "Monthly Attendance Report (Parent)",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.GUARDIAN,
        "allowed_sender_roles": [
            RoleChoices.MANAGER,
            RoleChoices.COUNSELLOR,
            RoleChoices.BATCH_MANAGER,
        ],
        "allowed_recipient_types": [RecipientType.GUARDIAN, RecipientType.STUDENT],
        "available_variables": [
            "guardian_name",
            "student_name",
            "courses",
            "month_label",
            "present_days",
            "late_days",
            "absent_days",
            "leave_days",
            "total_days",
            "attendance_pct",
            "attendance_note",
            "institute_name",
        ],
        "body": (
            "Dear {guardian_name},\n\n"
            "Monthly Attendance Report ({month_label}) — {institute_name}\n\n"
            "Student: {student_name}\n"
            "Course(s): {courses}\n"
            "Present: {present_days} day(s) (Late: {late_days})\n"
            "Absent: {absent_days} day(s) | Leave: {leave_days} day(s)\n"
            "Overall Attendance: {attendance_pct}% ({present_days}/{total_days} classes)\n"
            "{attendance_note}"
            "Thank you for your support.\n"
            "— {institute_name}"
        ),
    },
{
        "event_code": "ENQUIRY_INFO",
        "title": "Enquiry Information & Course Details",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.ENQUIRY,
        "allowed_sender_roles": [RoleChoices.MANAGER, RoleChoices.COUNSELLOR],
        "allowed_recipient_types": [RecipientType.ENQUIRY],
        "available_variables": [
            "enquiry_name",
            "courses",
            "center_name",
            "preferred_batch",
            "counsellor_name",
            "counsellor_phone",
            "institute_name",
        ],
        "body": (
            "Hello {enquiry_name},\n\n"
            "Thank you for enquiring at {institute_name}!\n\n"
            "Interested Course(s): {courses}\n"
            "Preferred Center: {center_name}\n"
            "Preferred Batch: {preferred_batch}\n\n"
            "For fees, batch timings, or a free counseling visit, reply here or contact "
            "{counsellor_name}{counsellor_phone}.\n"
            "— {institute_name}"
        ),
    },
    {
        "event_code": "ENQUIRY_TELECALLER_UPDATE",
        "title": "Enquiry Follow-Up Update Request (TeleCaller)",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.TELECALLER,
        "allowed_sender_roles": [RoleChoices.MANAGER, RoleChoices.COUNSELLOR],
        "allowed_recipient_types": [RecipientType.TELECALLER, RecipientType.MANAGER],
        "available_variables": [
            "telecaller_name",
            "enquiry_name",
            "enquiry_mobile",
            "courses",
            "enquiry_status",
            "next_followup",
            "last_call_summary",
            "requested_by_name",
            "custom_note",
            "institute_name",
        ],
        "body": (
            "Hi {telecaller_name},\n\n"
            "Please share a follow-up update on this enquiry ({institute_name}):\n\n"
            "Lead: {enquiry_name} ({enquiry_mobile})\n"
            "Courses: {courses}\n"
            "Current Status: {enquiry_status}\n"
            "Next Follow-Up: {next_followup}\n"
            "Last Call: {last_call_summary}\n"
            "{custom_note}"
            "Kindly call and update the status in the MIS.\n"
            "— {requested_by_name}"
        ),
    },
    {
        "event_code": "GENERAL_NOTICE",
        "title": "General Staff / Student Notice",
        "category": WhatsAppTemplate.Category.UTILITY,
        "default_recipient_type": RecipientType.STUDENT,
        "allowed_sender_roles": ALL_STAFF_ROLES,
        "allowed_recipient_types": [c[0] for c in RecipientType.choices],
        "available_variables": ["recipient_name", "student_name", "employee_name", "date", "institute_name"],
        "body": (
            "Hello {recipient_name},\n\n"
            "Update from {institute_name} ({date})."
        ),
    },
]

DEFAULT_TEMPLATES_MAP = {item["event_code"]: item for item in DEFAULT_TEMPLATES}


def ensure_default_templates():
    """Seeds missing default templates in 1 query without overwriting Manager customizations."""
    existing_codes = set(WhatsAppTemplate.objects.values_list("event_code", flat=True))
    missing = [
        WhatsAppTemplate(
            event_code=item["event_code"],
            title=item["title"],
            category=item["category"],
            body=item["body"],
            allowed_sender_roles=item["allowed_sender_roles"],
            allowed_recipient_types=item["allowed_recipient_types"],
            default_recipient_type=item["default_recipient_type"],
            available_variables=item["available_variables"],
            is_active=True,
        )
        for item in DEFAULT_TEMPLATES
        if item["event_code"] not in existing_codes
    ]
    if missing:
        WhatsAppTemplate.objects.bulk_create(missing, ignore_conflicts=True)


def reset_template_to_default(template: WhatsAppTemplate, user=None) -> bool:
    """Restores a seeded template back to its factory wording (Manager-only)."""
    spec = DEFAULT_TEMPLATES_MAP.get(template.event_code)
    if not spec:
        return False
    template.title = spec["title"]
    template.category = spec["category"]
    template.body = spec["body"]
    template.allowed_sender_roles = spec["allowed_sender_roles"]
    template.allowed_recipient_types = spec["allowed_recipient_types"]
    template.default_recipient_type = spec["default_recipient_type"]
    template.available_variables = spec["available_variables"]
    template.updated_by = user
    template.save()
    return True

PLACEHOLDER_GROUPS = [
    (
        "Student & Courses",
        [
            ("student_name", "Student Name"),
            ("courses", "Course(s)"),
            ("center_name", "Center"),
            ("joining_date", "Joining Date"),
            ("counsellor_name", "Counsellor"),
            ("trainer_name", "Trainer"),
            ("from_center", "Previous Center"),
            ("from_batch", "Previous Batch"),
            ("to_center", "New Center"),
            ("to_batch", "New Batch"),
            ("to_batch_timing", "New Batch Timing"),
            ("student_mobile", "Student Mobile"),
        ],
    ),
    (
        "Fees & Receipts",
        [
            ("amount", "Amount (₹)"),
            ("due_date", "Due Date"),
            ("days_overdue", "Days Overdue"),
            ("remaining_fee", "Remaining Fee (₹)"),
            ("receipt_no", "Receipt No"),
            ("payment_mode", "Payment Mode"),
        ],
    ),
    (
        "Attendance & Staff",
        [
            ("employee_name", "Staff / Trainer Name"),
            ("date", "Date"),
            ("in_time", "Check-In Time"),
            ("late_display", "Late Time"),
            ("monthly_late_total", "Monthly Late Total"),
            ("unmarked_count", "Unmarked Count"),
            ("remarks", "Remarks"),
            ("guardian_name", "Guardian / Parent Name"),
            ("month_label", "Report Month (e.g., Dec 2026)"),
            ("present_days", "Present Days"),
            ("late_days", "Late Days"),
            ("absent_days", "Absent Days"),
            ("leave_days", "Leave Days"),
            ("total_days", "Total Class Days"),
            ("attendance_pct", "Attendance %"),
            ("attendance_note", "Low Attendance Note"),
        ],
    ),
    (
        "General",
        [
            ("recipient_name", "Recipient Name"),
            ("institute_name", "Institute Name"),
        ],
    ),
    (
        "Enquiries & TeleCalling",
        [
            ("enquiry_name", "Enquiry / Lead Name"),
            ("enquiry_mobile", "Enquiry Mobile"),
            ("enquiry_status", "Enquiry Status"),
            ("preferred_batch", "Preferred Batch"),
            ("next_followup", "Next Follow-Up"),
            ("last_call_summary", "Last Call Summary"),
            ("telecaller_name", "TeleCaller Name"),
            ("counsellor_phone", "Counsellor Phone"),
            ("requested_by_name", "Requested By"),
            ("custom_note", "Optional Note"),
        ],
    ),
]