"""Plain-text school email templates with {{variables}}, and the shared HTML layout.

Each template lists the only variables it may use, so a school's own wording cannot reach
other data. A school override is a versioned row in notification_templates. HTML is always
built here from the escaped text, so no template can add markup, scripts or images.
"""

from dataclasses import dataclass, field
from html import escape
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notifications import NotificationTemplate

EMAIL = "EMAIL"
LOCALE = "en"
MAX_SUBJECT = 200
MAX_BODY = 5000
MAX_VALUE = 4000
DEFAULT_COLOUR = "#1d4ed8"
_VARIABLE = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_COLOUR = re.compile(r"#[0-9A-Fa-f]{6}")

# Sample values double as the list of allowed variables and as preview data.
_COMMON = {
    "guardian_name": "Asha Rao",
    "school_name": "Example School",
    "portal_link": "https://portal.example.com/parent",
}
_STUDENT = {**_COMMON, "student_name": "Rohan Rao", "class_name": "Class 5 - A"}
_FEE = {
    **_STUDENT, "academic_year": "2026-2027", "due_date": "15 January 2027",
    "total_amount": "₹40,000.00", "paid_amount": "₹25,000.00", "balance_amount": "₹15,000.00",
}
_ATTENDANCE = {**_STUDENT, "attendance_date": "12 January 2027", "attendance_status": "Absent"}
_PAYMENT = {
    **_STUDENT, "academic_year": "2026-2027", "fee_name": "Annual fee", "amount": "₹15,000.00",
    "receipt_number": "RCP-2027-000123", "payment_date": "12 January 2027", "payment_method": "UPI",
    "transaction_reference": "TXN123456", "balance_amount": "₹0.00",
}
_HOMEWORK = {
    **_STUDENT, "subject_name": "Mathematics", "homework_title": "Fractions worksheet",
    "due_date": "15 January 2027", "instructions": "Complete questions 1 to 10.",
}
_EXAM = {
    **_STUDENT, "academic_year": "2026-2027", "exam_title": "Half-yearly examination",
    "exam_timetable": "Mon, 18 January 2027, 10:00 to 12:00: Mathematics (Room 4)",
    "instructions": "Arrive 15 minutes early.",
}
_RESULT = {**_STUDENT, "academic_year": "2026-2027", "term_name": "Term 1"}
_ANNOUNCEMENT = {
    **_COMMON, "announcement_title": "School closed on Friday",
    "announcement_body": "The school will be closed on Friday for a public holiday.",
    "sender_name": "Meera Iyer",
}


class TemplateError(ValueError):
    """A template problem that is safe to show to the administrator."""


@dataclass(frozen=True)
class EmailTemplate:
    code: str
    name: str
    category: str  # resolver event type, preference event type and school switch
    source: str  # outbox aggregate_type
    variables: dict[str, str] = field(repr=False)
    subject: str
    body: str
    # Used instead for a guardian who never got the original message.
    first_time: str | None = None


_FEE_LINES = (
    "Academic year: {{academic_year}}\nTotal fee: {{total_amount}}\nPaid so far: {{paid_amount}}\n"
    "Balance: {{balance_amount}}\n\nSee the details in the parent portal:\n{{portal_link}}\n\n"
    "If you have already paid, please ignore this message."
)
_HOMEWORK_LINES = (
    "Subject: {{subject_name}}\nTitle: {{homework_title}}\nDue date: {{due_date}}\n\n{{instructions}}\n\n"
    "See it in the parent portal:\n{{portal_link}}"
)
_EXAM_LINES = "{{exam_timetable}}\n\n{{instructions}}"

EMAIL_TEMPLATES: dict[str, EmailTemplate] = {t.code: t for t in (
    EmailTemplate(
        "FEE_UPCOMING", "Fee due soon", "FEE_REMINDER", "student_fee_ledger", _FEE,
        "Fee for {{student_name}} is due on {{due_date}}",
        "Dear {{guardian_name}},\n\nThe school fee for {{student_name}} ({{class_name}}) is due on "
        "{{due_date}}.\n\n" + _FEE_LINES,
    ),
    EmailTemplate(
        "FEE_DUE", "Fee due today", "FEE_REMINDER", "student_fee_ledger", _FEE,
        "Fee for {{student_name}} is due today",
        "Dear {{guardian_name}},\n\nThe school fee for {{student_name}} ({{class_name}}) is due today, "
        "{{due_date}}.\n\n" + _FEE_LINES,
    ),
    EmailTemplate(
        "FEE_OVERDUE", "Fee overdue", "FEE_REMINDER", "student_fee_ledger", {**_FEE, "days_overdue": "7"},
        "Fee for {{student_name}} is overdue",
        "Dear {{guardian_name}},\n\nThe school fee for {{student_name}} ({{class_name}}) was due on "
        "{{due_date}}. Days overdue: {{days_overdue}}.\n\n" + _FEE_LINES,
    ),
    EmailTemplate(
        "ATTENDANCE_ABSENCE", "Absence alert", "ATTENDANCE_ABSENCE", "attendance_session", _ATTENDANCE,
        "{{student_name}} was marked absent on {{attendance_date}}",
        "Dear {{guardian_name}},\n\n{{student_name}} ({{class_name}}) was marked absent on "
        "{{attendance_date}}.\n\nIf you did not expect this, please contact the school.\n\n"
        "See the attendance record:\n{{portal_link}}",
    ),
    EmailTemplate(
        "ATTENDANCE_LATE", "Late arrival alert", "ATTENDANCE_LATE", "attendance_session",
        {**_ATTENDANCE, "attendance_status": "Late"},
        "{{student_name}} was marked late on {{attendance_date}}",
        "Dear {{guardian_name}},\n\n{{student_name}} ({{class_name}}) was marked late on "
        "{{attendance_date}}.\n\nSee the attendance record:\n{{portal_link}}",
    ),
    EmailTemplate(
        "PAYMENT_RECEIPT", "Payment receipt", "PAYMENT_CONFIRMATION", "fee_payment", _PAYMENT,
        "Payment receipt {{receipt_number}} for {{student_name}}",
        "Dear {{guardian_name}},\n\nThe school has received your fee payment for {{student_name}} "
        "({{class_name}}).\n\nReceipt number: {{receipt_number}}\nAmount: {{amount}}\n"
        "Date: {{payment_date}}\nPayment method: {{payment_method}}\n"
        "Transaction reference: {{transaction_reference}}\nFee: {{fee_name}}, {{academic_year}}\n"
        "Balance now: {{balance_amount}}\n\nSee and print the receipt:\n{{portal_link}}",
    ),
    EmailTemplate(
        "PAYMENT_REVERSED", "Payment refunded or reversed", "PAYMENT_CONFIRMATION", "fee_payment",
        {**_PAYMENT, "reversal_type": "refunded", "reversal_date": "14 January 2027", "balance_amount": "₹15,000.00"},
        "Payment {{receipt_number}} for {{student_name}} was {{reversal_type}}",
        "Dear {{guardian_name}},\n\nThe fee payment below for {{student_name}} ({{class_name}}) was "
        "{{reversal_type}} on {{reversal_date}}. Its receipt is no longer valid.\n\n"
        "Receipt number: {{receipt_number}}\nAmount: {{amount}}\nPaid on: {{payment_date}}\n"
        "Balance now: {{balance_amount}}\n\nIf you have a question, please contact the school.\n\n"
        "See the fee record:\n{{portal_link}}",
    ),
    EmailTemplate(
        "HOMEWORK_ASSIGNED", "New homework", "HOMEWORK", "homework", _HOMEWORK,
        "{{subject_name}} homework for {{student_name}}: {{homework_title}}",
        "Dear {{guardian_name}},\n\n{{student_name}} ({{class_name}}) has new homework.\n\n" + _HOMEWORK_LINES,
    ),
    EmailTemplate(
        "HOMEWORK_UPDATED", "Homework changed", "HOMEWORK", "homework", _HOMEWORK,
        "Changed: {{subject_name}} homework for {{student_name}}: {{homework_title}}",
        "Dear {{guardian_name}},\n\nThe teacher changed this homework for {{student_name}} "
        "({{class_name}}). These details replace the earlier ones.\n\n" + _HOMEWORK_LINES,
        first_time="HOMEWORK_ASSIGNED",
    ),
    EmailTemplate(
        "HOMEWORK_CANCELLED", "Homework cancelled", "HOMEWORK", "homework",
        {k: v for k, v in _HOMEWORK.items() if k != "instructions"},
        "Cancelled: {{subject_name}} homework for {{student_name}}: {{homework_title}}",
        "Dear {{guardian_name}},\n\nThis homework for {{student_name}} ({{class_name}}) was cancelled. "
        "Nothing needs to be submitted.\n\nSubject: {{subject_name}}\nTitle: {{homework_title}}\n"
        "Earlier due date: {{due_date}}",
    ),
    EmailTemplate(
        "EXAM_SCHEDULE_PUBLISHED", "Exam schedule", "EXAM_SCHEDULE", "exam_schedule", _EXAM,
        "{{exam_title}}: schedule for {{student_name}}",
        "Dear {{guardian_name}},\n\nThe schedule for {{exam_title}} ({{academic_year}}) is ready for "
        "{{student_name}} ({{class_name}}).\n\n" + _EXAM_LINES,
    ),
    EmailTemplate(
        "EXAM_SCHEDULE_UPDATED", "Exam schedule changed", "EXAM_SCHEDULE", "exam_schedule", _EXAM,
        "Changed: {{exam_title}} schedule for {{student_name}}",
        "Dear {{guardian_name}},\n\nThe schedule for {{exam_title}} ({{academic_year}}) has changed for "
        "{{student_name}} ({{class_name}}). This schedule replaces the earlier one.\n\n" + _EXAM_LINES,
        first_time="EXAM_SCHEDULE_PUBLISHED",
    ),
    EmailTemplate(
        "EXAM_SCHEDULE_CANCELLED", "Exam schedule cancelled", "EXAM_SCHEDULE", "exam_schedule",
        {k: v for k, v in _EXAM.items() if k not in {"exam_timetable", "instructions"}},
        "Cancelled: {{exam_title}} for {{student_name}}",
        "Dear {{guardian_name}},\n\n{{exam_title}} ({{academic_year}}) is cancelled for {{student_name}} "
        "({{class_name}}). Please ignore the earlier schedule. The school will send a new schedule if "
        "the exam is planned again.",
    ),
    EmailTemplate(
        "RESULT_PUBLISHED", "Results published", "RESULT", "result_publication", _RESULT,
        "{{term_name}} results for {{student_name}} are ready",
        "Dear {{guardian_name}},\n\nThe {{term_name}} results ({{academic_year}}) for {{student_name}} "
        "({{class_name}}) are ready.\n\nSign in to the parent portal to see them:\n{{portal_link}}\n\n"
        "To protect your child's privacy, marks are not included in this email.",
    ),
    EmailTemplate(
        "ANNOUNCEMENT", "School announcement", "ANNOUNCEMENT", "notice", _ANNOUNCEMENT,
        "{{announcement_title}}",
        "Dear {{guardian_name}},\n\n{{announcement_body}}\n\n{{sender_name}}\n{{school_name}}",
    ),
)}


def _tidy(value: str) -> str:
    """Drop control characters and runs of blank lines; keep single line breaks."""
    value = _CONTROL.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))
    return re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", value).strip()


def validate_template(code: str, subject: str, body: str) -> tuple[str, str]:
    """The cleaned subject and body, or TemplateError naming what to fix."""
    spec = EMAIL_TEMPLATES[code]
    subject, body = " ".join((subject or "").split()), _tidy(body or "")
    if not 1 <= len(subject) <= MAX_SUBJECT:
        raise TemplateError(f"The subject must be 1 to {MAX_SUBJECT} characters.")
    if not 1 <= len(body) <= MAX_BODY:
        raise TemplateError(f"The message must be 1 to {MAX_BODY} characters.")
    for text in (subject, body):
        unknown = sorted(set(_VARIABLE.findall(text)) - spec.variables.keys())
        if unknown:
            raise TemplateError(f"This template cannot use: {', '.join(unknown)}.")
        rest = _VARIABLE.sub("", text)
        if "{{" in rest or "}}" in rest:
            raise TemplateError("Write variables as {{variable_name}}.")
    return subject, body


def render(template: str, values: dict[str, str]) -> str:
    """Fill every variable in one pass, so a value can never introduce another variable."""
    return _VARIABLE.sub(lambda match: values[match.group(1)], template)


def render_message(subject: str, body: str, values: dict[str, str]) -> tuple[str, str]:
    values = {name: _tidy(str(value)) for name, value in values.items()}
    values = {name: v if len(v) <= MAX_VALUE else v[:MAX_VALUE].rstrip() + "..." for name, v in values.items()}
    title = " ".join(render(subject, values).split())
    return title[:MAX_SUBJECT] or "School message", _tidy(render(body, values))


async def school_template(session: AsyncSession, school_id: str, code: str) -> NotificationTemplate | None:
    """The school's own active wording, or None when it uses the default."""
    return await session.scalar(
        select(NotificationTemplate)
        .where(
            NotificationTemplate.school_id == school_id,
            NotificationTemplate.code == code,
            NotificationTemplate.channel == EMAIL,
            NotificationTemplate.locale == LOCALE,
            NotificationTemplate.is_active.is_(True),
        )
        .order_by(NotificationTemplate.version.desc())
        .limit(1)
    )


def footer_text(profile: dict, preferences_link: str) -> str:
    contact = " | ".join(str(v).strip() for v in (profile.get("contact_phone"), profile.get("contact_email")) if v)
    lines = [str(profile["name"]), *([contact] if contact else [])]
    lines.append(f"You get this email because {profile['name']} has you registered as a guardian.")
    lines.append(f"Choose which emails you get: {preferences_link}")
    return "\n".join(lines)


def text_layout(body: str, footer: str) -> str:
    return f"{body}\n\n--\n{footer}"


def html_layout(
    profile: dict, subject: str, body: str, footer: str, *, portal_link: str, preferences_link: str,
) -> str:
    """HTML built from escaped text. Only the application's own two links become clickable."""
    raw_colour = str(profile.get("primary_color_hex") or "")
    colour = raw_colour if _COLOUR.fullmatch(raw_colour) else DEFAULT_COLOUR

    def block(text: str, link: str) -> str:
        safe = escape(link)
        anchor = f'<a href="{safe}" style="color:{colour}">{safe}</a>'
        html = re.sub(re.escape(safe) + r"(?![\w/?#=%-])", lambda _: anchor, escape(text))
        return html.replace("\n", "<br>")

    paragraphs = "".join(f"<p>{block(part, portal_link)}</p>" for part in body.split("\n\n"))
    return (
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{escape(subject)}</title></head>'
        '<body style="margin:0;background:#f4f6f8;font-family:Arial,sans-serif;color:#1f2937;line-height:1.5">'
        '<div style="max-width:600px;margin:0 auto;background:#ffffff">'
        f'<div style="padding:16px 24px;border-bottom:4px solid {colour};font-size:18px;font-weight:bold">'
        f'{escape(str(profile["name"]))}</div>'
        f'<div style="padding:8px 24px">{paragraphs}</div>'
        f'<div style="padding:12px 24px;border-top:1px solid #e5e7eb;font-size:12px;color:#4b5563">'
        f"{block(footer, preferences_link)}</div>"
        "</div></body></html>"
    )
