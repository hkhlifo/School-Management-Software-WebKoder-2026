"""
Centralized Notification Service
Authoritative engine for dynamically resolving student contact numbers
and dispatching SMS/WhatsApp notifications across Fee Reminders and Daily Attendance Alerts.
"""
from dataclasses import dataclass
from datetime import datetime, timezone, date, time, timedelta
from decimal import Decimal
import json
import logging
import re
import uuid
from typing import Optional, Dict, Any, List
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import String, cast, select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.student_lifecycle import (
    GuardianProfile,
    GuardianRelationship,
    StudentEnrollment,
    StudentProfile,
)
from app.models.academic import Class, Section
from app.models.user import User
from app.models.fee_ledger import StudentFeeLedger, FeeReminderLog
from app.models.notifications import SchoolNotificationSetting
from app.models.tenant import Tenant
from app.models.audit import AuditLog

logger = logging.getLogger("notifications")


class StudentNotificationRecipient(BaseModel):
    student_id: str
    student_name: str
    admission_number: str
    primary_contact_number: Optional[str] = None
    secondary_contact_number: Optional[str] = None
    preferred_phone: Optional[str] = None
    parent_name: str
    class_name: Optional[str] = None
    section_name: Optional[str] = None


class SMSDispatchResult(BaseModel):
    message_id: str
    phone: str
    channel: str
    message_body: str
    status: str
    carrier_ack: str
    timestamp: datetime


@dataclass(frozen=True)
class FeeReminderWindow:
    local_date: date
    start: datetime
    end: datetime


async def fee_reminder_window(
    session: AsyncSession, school_id: str, *, at: datetime | None = None,
) -> FeeReminderWindow:
    tz_name = await session.scalar(select(SchoolNotificationSetting.timezone).where(
        SchoolNotificationSetting.school_id == school_id,
    ))
    try:
        zone = ZoneInfo(tz_name or "Asia/Kolkata")
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("Asia/Kolkata")
    today = (at or datetime.now(timezone.utc)).astimezone(zone).date()
    return FeeReminderWindow(
        today,
        datetime.combine(today, time.min, zone),
        datetime.combine(today + timedelta(days=1), time.min, zone),
    )


def _valid_reminder_phone(value: str | None) -> str | None:
    if not value:
        return None
    compact = re.sub(r"[\s().-]", "", value)
    return compact if re.fullmatch(r"\+?[1-9][0-9]{7,14}", compact) else None


async def _resolve_tenant_name(session: AsyncSession, tenant_or_school_id: str) -> str:
    tenant_name = await session.scalar(
        select(Tenant.name)
        .where(
            or_(
                Tenant.school_id == str(tenant_or_school_id),
                cast(Tenant.id, String) == str(tenant_or_school_id),
            )
        )
        .execution_options(ignore_tenant=True)
        .limit(1)
    )
    return tenant_name or "WebKoder School ERP Software"


async def _resolve_actor_id(session: AsyncSession, actor_id: Optional[str], school_id: Optional[str] = None) -> Optional[str]:
    """Ensure actor_id matches an existing user in the tenant or fallback to tenant admin."""
    if actor_id:
        stmt = select(User.id).where(User.id == actor_id)
        if school_id:
            stmt = stmt.where(User.school_id == school_id)
        user_exists = (await session.execute(stmt)).scalars().first()
        if user_exists:
            return user_exists

    if school_id:
        admin_u = (await session.execute(
            select(User.id).where(User.school_id == school_id, User.user_type.in_(["admin", "principal"])).limit(1)
        )).scalars().first()
        if admin_u:
            return admin_u

    return actor_id


class NotificationService:
    """
    Centralized communication and SMS notification engine.
    Single source of truth for resolving student contact numbers and dispatching alerts.
    """

    @staticmethod
    async def get_student_notification_recipient(
        session: AsyncSession,
        student_id: str,
        tenant_id: Optional[str] = None,
        *,
        for_fee_reminder: bool = False,
    ) -> StudentNotificationRecipient:
        """
        Dynamically fetch the registered contact numbers for a student.
        Prioritizes primary_contact_number from StudentProfile as the authoritative source of truth.
        Fallback sequence: primary_contact_number -> guardian phone -> student_mobile -> None.
        
        This resolver is architected for universal reuse across:
        - Fee Payment Reminders
        - Daily Attendance Absence Alerts
        - Academic Report Notifications
        """
        # 1. Fetch Student Profile with tenant check
        prof = await session.get(StudentProfile, student_id)
        if not prof or (tenant_id and prof.school_id != tenant_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Student profile with ID '{student_id}' not found.",
            )
        resolved_tenant = tenant_id or prof.school_id

        # 2. Fetch Active Enrollment & Class Details
        enr_stmt = (
            select(StudentEnrollment, Class.name.label("class_name"), Section.name.label("section_name"))
            .outerjoin(Class, StudentEnrollment.class_id == Class.id)
            .outerjoin(Section, StudentEnrollment.section_id == Section.id)
            .where(
                StudentEnrollment.student_id == student_id,
                StudentEnrollment.school_id == resolved_tenant,
                StudentEnrollment.status == "ACTIVE",
            )
            .order_by(StudentEnrollment.created_at.desc())
            .limit(1)
        )
        enr_row = (await session.execute(enr_stmt)).first()
        class_name = enr_row.class_name if enr_row else "General"
        section_name = enr_row.section_name if enr_row else None

        # 3. Fetch Primary Guardian Info (must be active and verified, not revoked)
        guard_stmt = (
            select(
                GuardianProfile.display_name, GuardianProfile.relationship_contact_phone,
                GuardianRelationship.status, GuardianRelationship.access_status,
                GuardianRelationship.verification_status,
            )
            .join(GuardianRelationship, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
            .where(
                GuardianRelationship.student_id == student_id,
                GuardianRelationship.school_id == resolved_tenant,
                GuardianProfile.school_id == resolved_tenant,
                GuardianRelationship.is_primary_contact == True,
            )
            .order_by(GuardianRelationship.created_at.desc())
        )
        if not for_fee_reminder:
            guard_stmt = guard_stmt.where(
                or_(
                    GuardianRelationship.access_status.is_(None),
                    GuardianRelationship.access_status == "ACTIVE",
                ),
                or_(
                    GuardianRelationship.verification_status.is_(None),
                    GuardianRelationship.verification_status.in_(["OTP_VERIFIED", "ADMIN_APPROVED"]),
                ),
            )
        guard_row = (await session.execute(guard_stmt.limit(1))).first()
        parent_name = guard_row[0] if guard_row and guard_row[0] else "Parent / Guardian"
        guardian_phone = guard_row[1] if guard_row and guard_row[1] else None

        # 4. Resolve Preferred Contact Number:
        # STRICT PRIORITY: primary_contact_number > guardian_phone > student_mobile
        preferred_phone = (
            prof.primary_contact_number
            or guardian_phone
            or prof.student_mobile
            or None
        )
        if for_fee_reminder:
            guardian_allowed = guard_row is None or (
                guard_row.status == "ACTIVE"
                and guard_row.access_status == "ACTIVE"
                and guard_row.verification_status in ("OTP_VERIFIED", "ADMIN_APPROVED")
            )
            preferred_phone = (
                _valid_reminder_phone(prof.primary_contact_number) or _valid_reminder_phone(guardian_phone)
            ) if guardian_allowed else None
        elif preferred_phone in ("—", "N/A", ""):
            preferred_phone = None

        student_name_val = prof.full_name
        if not student_name_val and not for_fee_reminder and prof.user:
            student_name_val = prof.user.name
        return StudentNotificationRecipient(
            student_id=prof.id,
            student_name=student_name_val or "Student",
            admission_number=prof.admission_number or "N/A",
            primary_contact_number=prof.primary_contact_number,
            secondary_contact_number=prof.secondary_contact_number,
            preferred_phone=preferred_phone,
            parent_name=parent_name,
            class_name=class_name,
            section_name=section_name,
        )

    @staticmethod
    def dispatch_sms(
        phone: str,
        message_body: str,
        channel: str = "SMS",
    ) -> SMSDispatchResult:
        """
        Mockable production-grade SMS gateway dispatcher.
        Constructs transmission payload, logs telemetry, and simulates gateway dispatch.
        Can be connected to Twilio / AWS SNS / Gupshup / Fast2SMS via provider adapters.
        """
        msg_id = f"SMS-{uuid.uuid4().hex[:12].upper()}"
        carrier_ack = f"DELIV_ACK_GATEWAY_{uuid.uuid4().hex[:8]}"
        now_utc = datetime.now(timezone.utc)

        logger.info(
            "SMS gateway dispatch: message_id=%s channel=%s length=%d",
            msg_id, channel, len(message_body),
        )

        return SMSDispatchResult(
            message_id=msg_id,
            phone=phone,
            channel=channel,
            message_body=message_body,
            status="SENT",
            carrier_ack=carrier_ack,
            timestamp=now_utc,
        )

    @staticmethod
    async def dispatch_fee_payment_reminder(
        session: AsyncSession,
        tenant_id: str,
        ledger_id: str,
        actor_user_id: Optional[str] = None,
        school_name: Optional[str] = None,
        *,
        window: FeeReminderWindow | None = None,
        due_before: date | None = None,
    ) -> tuple[FeeReminderLog, bool]:
        """
        Record one simulated fee reminder per ledger and school-local date.
        """
        ledger = await session.scalar(
            select(StudentFeeLedger)
            .where(StudentFeeLedger.tenant_id == tenant_id, StudentFeeLedger.id == ledger_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not ledger:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Ledger '{ledger_id}' not found for tenant '{tenant_id}'.",
            )

        now = datetime.now(timezone.utc)
        if window is None or not window.start <= now < window.end:
            window = await fee_reminder_window(session, tenant_id, at=now)
        balance = ledger.total_amount - ledger.paid_amount
        if balance <= 0 or (due_before is not None and ledger.due_date >= due_before):
            raise HTTPException(409, "This ledger has no eligible outstanding balance.")

        existing = await session.scalar(select(FeeReminderLog).where(
            FeeReminderLog.tenant_id == tenant_id,
            FeeReminderLog.ledger_id == ledger_id,
            FeeReminderLog.channel == "SMS",
            FeeReminderLog.delivery_status.in_(["SIMULATED", "SENT"]),
            FeeReminderLog.sent_at >= window.start,
            FeeReminderLog.sent_at < window.end,
        ).order_by(FeeReminderLog.sent_at.desc(), FeeReminderLog.id).limit(1))
        if existing:
            return existing, False

        recipient = await NotificationService.get_student_notification_recipient(
            session=session,
            student_id=ledger.student_id,
            tenant_id=tenant_id,
            for_fee_reminder=True,
        )

        if not recipient.preferred_phone:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No eligible fee reminder contact is registered for this student.",
            )

        school_label = school_name or await _resolve_tenant_name(session, tenant_id)
        sms_body = (
            f"Dear {recipient.parent_name}, Fee Reminder from {school_label}: "
            f"Fee account for {recipient.student_name} ({recipient.class_name}). "
            f"Total: ₹{ledger.total_amount:,.2f}, Paid: ₹{ledger.paid_amount:,.2f}. "
            f"Current Outstanding Balance: ₹{balance:,.2f}. "
            f"Due Date: {ledger.due_date}. Please clear the remaining ₹{balance:,.2f}."
        )

        # Dispatch via centralized SMS gateway
        dispatch_result = NotificationService.dispatch_sms(
            phone=recipient.preferred_phone,
            message_body=sms_body,
            channel="SMS",
        )
        if dispatch_result.status != "SENT":
            raise HTTPException(503, "The fee reminder simulation did not complete.")

        # Record FeeReminderLog
        reminder = FeeReminderLog(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            ledger_id=ledger.id,
            student_id=recipient.student_id,
            recipient_phone=recipient.preferred_phone,
            recipient_name=recipient.parent_name,
            notified_balance=balance,
            channel="SMS",
            message_body=sms_body,
            delivery_status="SIMULATED",
            sent_at=now,
        )
        session.add(reminder)

        # Audit Log
        valid_actor = await session.scalar(
            select(User.id).where(User.id == actor_user_id, User.school_id == tenant_id)
        ) if actor_user_id else None
        session.add(
            AuditLog(
                school_id=tenant_id,
                actor_user_id=valid_actor,
                action="DISPATCH_SINGLE_SMS_FEE_REMINDER",
                target_type="FEE_REMINDER_LOG",
                target_id=reminder.id,
                details=json.dumps({
                    "ledger_id": ledger.id,
                    "student_id": recipient.student_id,
                    "balance_amount": str(balance),
                }),
            )
        )
        await session.flush()
        return reminder, True

    @staticmethod
    async def dispatch_attendance_absence_alert(
        session: AsyncSession,
        tenant_id: str,
        student_id: str,
        attendance_date: date,
        status_label: str = "ABSENT",
        reason: Optional[str] = None,
        actor_user_id: Optional[str] = None,
        school_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Reusable function for Daily Attendance module:
        Dynamically resolves the student's primary_contact_number and sends an absence alert.
        """
        recipient = await NotificationService.get_student_notification_recipient(
            session=session,
            student_id=student_id,
            tenant_id=tenant_id,
        )

        if not recipient.preferred_phone:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"No valid contact phone number registered for student '{recipient.student_name}' (ID: {student_id}). Notification aborted.",
            )

        school_label = school_name or await _resolve_tenant_name(session, tenant_id)
        date_str = attendance_date.strftime("%d-%b-%Y") if hasattr(attendance_date, "strftime") else str(attendance_date)
        reason_str = f" Reason: {reason}." if reason else ""
        sms_body = (
            f"Dear {recipient.parent_name}, Attendance Alert from {school_label}: "
            f"Your child {recipient.student_name} ({recipient.admission_number}, {recipient.class_name}) "
            f"was marked {status_label} on {date_str}.{reason_str} "
            f"Please contact the school office if you have any questions."
        )

        dispatch_result = NotificationService.dispatch_sms(
            phone=recipient.preferred_phone,
            message_body=sms_body,
            channel="SMS",
        )

        valid_actor = await _resolve_actor_id(session, actor_user_id, school_id=tenant_id)
        session.add(
            AuditLog(
                school_id=tenant_id,
                actor_user_id=valid_actor,
                action="DISPATCH_ATTENDANCE_ABSENCE_ALERT",
                target_type="STUDENT_PROFILE",
                target_id=student_id,
                details=json.dumps({
                    "student_id": student_id,
                    "attendance_date": str(attendance_date),
                    "status": status_label,
                    "carrier_ack": dispatch_result.carrier_ack,
                }),
            )
        )
        await session.flush()

        return {
            "success": True,
            "message_id": dispatch_result.message_id,
            "student_id": student_id,
            "student_name": recipient.student_name,
            "recipient_phone": recipient.preferred_phone,
            "primary_contact_number": recipient.primary_contact_number,
            "message_body": sms_body,
            "sent_at": dispatch_result.timestamp.isoformat(),
        }
