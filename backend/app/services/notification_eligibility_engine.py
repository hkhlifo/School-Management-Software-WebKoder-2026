from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant_context import current_tenant_ctx
from app.models.email_verification import EmailSuppression
from app.models.notifications import (
    Notification,
    NotificationChannel,
    NotificationDelivery,
    NotificationLifecycleStatus,
    SchoolNotificationSetting,
    SchoolSenderIdentity,
)
from app.models.school import School
from app.models.student_lifecycle import StudentProfile
from app.models.tenant import Tenant, TenantStatus
from app.services.notification_recipient_resolver import (
    NotificationRecipientResolver,
    RecipientResolutionResult,
    ResolvedNotificationRecipient,
    normalize_email,
)


@dataclass(frozen=True)
class EligibilityCheckDetail:
    name: str
    passed: bool
    reason_code: Optional[str] = None
    detail: str = ""


@dataclass(frozen=True)
class RecipientEligibilityDecision:
    guardian_profile_id: Optional[str]
    recipient_user_id: Optional[str]
    guardian_name: Optional[str]
    relationship_type: Optional[str]
    channel: str
    eligible: bool
    decision_code: str
    reason_codes: List[str]
    authorized_destination: Optional[str]
    sender_identity_id: Optional[str]
    is_primary: bool
    checks: Dict[str, EligibilityCheckDetail] = field(default_factory=dict)
    resolved_recipient: Optional[ResolvedNotificationRecipient] = None


@dataclass(frozen=True)
class NotificationEligibilityReport:
    school_id: str
    student_id: str
    event_type: str
    channel: str
    idempotency_key: Optional[str]
    school_operational: bool
    school_settings_enabled: bool
    student_active: bool
    sender_identity_verified: bool
    sender_identity_id: Optional[str]
    duplicate_delivery_prevented: bool
    school_block_reasons: List[str]
    eligible_recipients: List[RecipientEligibilityDecision]
    ineligible_recipients: List[RecipientEligibilityDecision]
    all_decisions: List[RecipientEligibilityDecision]
    resolution_result: RecipientResolutionResult


_EXTERNAL_SENDER_CHANNELS: Set[str] = {
    NotificationChannel.EMAIL.value,
    NotificationChannel.SMS.value,
}
_OPERATIONAL_TENANT_STATUSES: Set[str] = {
    TenantStatus.ACTIVE.value,
    TenantStatus.GRACE_PERIOD.value,
}
_BLOCKING_DELIVERY_STATUSES: Set[str] = {
    NotificationLifecycleStatus.PENDING.value,
    NotificationLifecycleStatus.PROCESSING.value,
    NotificationLifecycleStatus.ACCEPTED_BY_PROVIDER.value,
    NotificationLifecycleStatus.DELIVERED.value,
    NotificationLifecycleStatus.UNKNOWN_OUTCOME.value,
    NotificationLifecycleStatus.SUPPRESSED.value,
}


class NotificationEligibilityEngine:
    """Evaluates all 11 notification eligibility dimensions without dispatching."""

    @staticmethod
    async def _check_school_operational(
        session: AsyncSession,
        school_id: str,
    ) -> tuple[bool, Optional[str], str]:
        bound_tenant_uuid: Optional[UUID] = current_tenant_ctx.get()
        tenant: Optional[Tenant] = None

        if bound_tenant_uuid is not None:
            tenant = await session.scalar(
                select(Tenant).where(Tenant.id == bound_tenant_uuid)
            )
        if tenant is None:
            tenant = await session.scalar(
                select(Tenant).where(
                    (Tenant.school_id == school_id) | (Tenant.school_code == school_id)
                )
            )

        if tenant is not None:
            status_val = (
                tenant.status.value
                if isinstance(tenant.status, TenantStatus)
                else str(tenant.status)
            )
            if status_val not in _OPERATIONAL_TENANT_STATUSES:
                return (
                    False,
                    "SCHOOL_TENANT_NOT_OPERATIONAL",
                    f"Tenant status {status_val!r} is not operational.",
                )

        school = await session.scalar(
            select(School)
            .where((School.id == school_id) | (School.code == school_id))
            .limit(1)
        )
        if school is not None and not school.is_active:
            return (
                False,
                "SCHOOL_INACTIVE",
                f"School {school_id!r} is inactive.",
            )

        return True, None, "School is operational."

    @staticmethod
    async def _check_sender_identity(
        session: AsyncSession,
        school_id: str,
        channel: str,
    ) -> tuple[bool, Optional[str], Optional[str], str]:
        if channel not in _EXTERNAL_SENDER_CHANNELS:
            return (
                True,
                None,
                None,
                f"Channel {channel} does not require an external sender identity.",
            )

        identity = await session.scalar(
            select(SchoolSenderIdentity)
            .where(
                SchoolSenderIdentity.school_id == school_id,
                SchoolSenderIdentity.channel == channel,
                SchoolSenderIdentity.is_active.is_(True),
                SchoolSenderIdentity.verification_status == "VERIFIED",
            )
            .order_by(
                SchoolSenderIdentity.is_default.desc(),
                SchoolSenderIdentity.created_at.asc(),
            )
        )
        if identity is None:
            return (
                False,
                None,
                "SENDER_IDENTITY_UNVERIFIED",
                f"No active VERIFIED sender identity configured for {school_id} on {channel}.",
            )
        return (
            True,
            str(identity.id),
            None,
            f"Verified sender identity {identity.id} available.",
        )

    @staticmethod
    async def _load_active_suppressions(
        session: AsyncSession,
        school_id: str,
        emails: Set[str],
    ) -> Set[str]:
        if not emails:
            return set()
        rows = (
            await session.scalars(
                select(EmailSuppression.normalized_email).where(
                    EmailSuppression.school_id == school_id,
                    EmailSuppression.is_active.is_(True),
                    EmailSuppression.normalized_email.in_(sorted(emails)),
                )
            )
        ).all()
        return {str(r) for r in rows if r}

    @staticmethod
    async def _load_existing_deliveries(
        session: AsyncSession,
        school_id: str,
        channel: str,
        idempotency_key: Optional[str],
    ) -> tuple[bool, Set[str], Set[str]]:
        """Returns (notification_exists, delivered_guardian_ids, delivered_user_ids)."""
        if not idempotency_key:
            return False, set(), set()

        existing_notifs = (
            await session.scalars(
                select(Notification).where(
                    Notification.school_id == school_id,
                    Notification.idempotency_key == idempotency_key,
                )
            )
        ).all()
        if not existing_notifs:
            return False, set(), set()

        notif_by_id = {str(n.id): n for n in existing_notifs}
        deliveries = (
            await session.scalars(
                select(NotificationDelivery).where(
                    NotificationDelivery.school_id == school_id,
                    NotificationDelivery.notification_id.in_(list(notif_by_id.keys())),
                    NotificationDelivery.channel == channel,
                    NotificationDelivery.provenance != "SIMULATED",
                    NotificationDelivery.status.in_(sorted(_BLOCKING_DELIVERY_STATUSES)),
                )
            )
        ).all()
        guardian_ids: Set[str] = set()
        user_ids: Set[str] = set()
        for d in deliveries:
            parent_notif = notif_by_id.get(str(d.notification_id))
            if parent_notif is not None:
                if parent_notif.guardian_profile_id is not None:
                    guardian_ids.add(str(parent_notif.guardian_profile_id))
                if parent_notif.recipient_user_id is not None:
                    user_ids.add(str(parent_notif.recipient_user_id))
        return True, guardian_ids, user_ids

    @classmethod
    async def evaluate(
        cls,
        session: AsyncSession,
        *,
        school_id: str,
        student_id: str,
        event_type: str,
        channel: str = NotificationChannel.EMAIL.value,
        idempotency_key: Optional[str] = None,
    ) -> NotificationEligibilityReport:
        """Evaluates all 11 eligibility rules and returns structured per-guardian decisions."""
        norm_channel = str(channel or NotificationChannel.EMAIL.value).strip().upper()
        resolution = await NotificationRecipientResolver.resolve_recipients(
            session,
            school_id=school_id,
            student_id=student_id,
            event_type=event_type,
            channel=norm_channel,
        )

        school_ok, school_reason, school_detail = await cls._check_school_operational(
            session,
            school_id,
        )
        sender_ok, sender_id, sender_reason, sender_detail = await cls._check_sender_identity(
            session,
            school_id,
            norm_channel,
        )

        candidate_emails: Set[str] = set()
        non_eligible_list = list(resolution.suppressed_recipients) + list(
            resolution.excluded_recipients
        )
        if norm_channel == NotificationChannel.EMAIL.value:
            for item in list(resolution.eligible_recipients) + non_eligible_list:
                if item.authorized_destination:
                    norm_addr = normalize_email(item.authorized_destination)
                    if norm_addr:
                        candidate_emails.add(norm_addr)

        school_setting = await session.scalar(
            select(SchoolNotificationSetting).where(
                SchoolNotificationSetting.school_id == school_id
            )
        )
        school_settings_enabled = True
        if school_setting is not None:
            if norm_channel == NotificationChannel.EMAIL.value and not school_setting.email_enabled:
                school_settings_enabled = False
            elif norm_channel == NotificationChannel.SMS.value and not school_setting.sms_enabled:
                school_settings_enabled = False
            elif norm_channel == NotificationChannel.IN_APP.value and not school_setting.in_app_enabled:
                school_settings_enabled = False
            if (
                school_settings_enabled
                and "ATTENDANCE" in str(event_type).upper()
                and not school_setting.attendance_alerts_enabled
            ):
                school_settings_enabled = False

        student_row = await session.scalar(
            select(StudentProfile).where(
                StudentProfile.school_id == school_id,
                StudentProfile.id == student_id,
            )
        )
        student_active = bool(
            student_row is not None and str(student_row.lifecycle_status).upper() == "ACTIVE"
        )

        suppressed_emails = await cls._load_active_suppressions(
            session,
            school_id,
            candidate_emails,
        )
        notif_exists, delivered_guardians, delivered_users = (
            await cls._load_existing_deliveries(
                session,
                school_id,
                norm_channel,
                idempotency_key,
            )
        )

        school_block_reasons: List[str] = []
        if not school_ok and school_reason:
            school_block_reasons.append(school_reason)
        if not school_settings_enabled:
            school_block_reasons.append("BLOCKED_BY_SCHOOL_SETTINGS")
        if not student_active:
            school_block_reasons.append("STUDENT_INACTIVE")
        if not sender_ok and sender_reason:
            school_block_reasons.append(sender_reason)

        eligible_decisions: List[RecipientEligibilityDecision] = []
        ineligible_decisions: List[RecipientEligibilityDecision] = []
        all_decisions: List[RecipientEligibilityDecision] = []

        # Process eligible candidates from resolver first, then suppressed/excluded candidates.
        for is_resolver_eligible, rec in (
            [(True, r) for r in resolution.eligible_recipients]
            + [(False, r) for r in non_eligible_list]
        ):
            reason_codes: List[str] = []
            checks: Dict[str, EligibilityCheckDetail] = {}

            # 1. School operational status
            checks["school_operational"] = EligibilityCheckDetail(
                name="school_operational",
                passed=school_ok,
                reason_code=school_reason,
                detail=school_detail,
            )
            if not school_ok and school_reason:
                reason_codes.append(school_reason)

            # 2. School notification settings
            checks["school_settings"] = EligibilityCheckDetail(
                name="school_settings",
                passed=school_settings_enabled,
                reason_code=None if school_settings_enabled else "BLOCKED_BY_SCHOOL_SETTINGS",
                detail="School notification settings check.",
            )
            if not school_settings_enabled:
                reason_codes.append("BLOCKED_BY_SCHOOL_SETTINGS")

            # 3. Student active status
            checks["student_active"] = EligibilityCheckDetail(
                name="student_active",
                passed=student_active,
                reason_code=None if student_active else "STUDENT_INACTIVE",
                detail="Student active enrollment check.",
            )
            if not student_active:
                reason_codes.append("STUDENT_INACTIVE")

            # 4 & 5 & 6 & 7 from resolver suppression_reason
            resolver_reasons = (
                [rec.suppression_reason]
                if (not is_resolver_eligible and rec.suppression_reason)
                else []
            )
            auth_failed = any(
                code
                in {
                    "GUARDIAN_NOT_AUTHORIZED",
                    "GUARDIAN_RELATIONSHIP_INACTIVE",
                    "GUARDIAN_RELATIONSHIP_UNVERIFIED",
                    "GUARDIAN_ACCESS_SUSPENDED",
                    "RELATIONSHIP_INACTIVE",
                    "USER_ACCOUNT_INACTIVE",
                }
                for code in resolver_reasons
            )
            checks["guardian_authorization"] = EligibilityCheckDetail(
                name="guardian_authorization",
                passed=not auth_failed,
                reason_code="GUARDIAN_NOT_AUTHORIZED" if auth_failed else None,
                detail="Guardian relationship and authorization check.",
            )

            perm_failed = any("PERMISSION" in code for code in resolver_reasons)
            checks["event_permissions"] = EligibilityCheckDetail(
                name="event_permissions",
                passed=not perm_failed,
                reason_code="EVENT_PERMISSION_DENIED" if perm_failed else None,
                detail=f"Event permission check for {event_type}.",
            )

            # 6. Email ownership verification MUST NOT block non-email channels.
            if norm_channel == NotificationChannel.EMAIL.value:
                email_verif_failed = any(
                    "EMAIL_NOT_VERIFIED" in code or "UNVERIFIED_EMAIL" in code
                    for code in resolver_reasons
                )
                checks["email_verification"] = EligibilityCheckDetail(
                    name="email_verification",
                    passed=not email_verif_failed,
                    reason_code="EMAIL_NOT_VERIFIED" if email_verif_failed else None,
                    detail="Verified email ownership required for EMAIL channel.",
                )
            else:
                checks["email_verification"] = EligibilityCheckDetail(
                    name="email_verification",
                    passed=True,
                    reason_code=None,
                    detail=f"Email verification not required for {norm_channel} channel.",
                )

            pref_failed = any("PREFERENCE" in code or "OPTED_OUT" in code for code in resolver_reasons)
            checks["recipient_preferences"] = EligibilityCheckDetail(
                name="recipient_preferences",
                passed=not pref_failed,
                reason_code="OPTED_OUT_BY_PREFERENCE" if pref_failed else None,
                detail="Guardian channel/event preference check.",
            )

            for rcode in resolver_reasons:
                if (
                    norm_channel != NotificationChannel.EMAIL.value
                    and (
                        "EMAIL_NOT_VERIFIED" in rcode
                        or "UNVERIFIED_EMAIL" in rcode
                        or (
                            rcode == "CHANNEL_DESTINATION_RESOLUTION_NOT_SUPPORTED_IN_02B"
                            and norm_channel in {NotificationChannel.IN_APP.value, NotificationChannel.PUSH.value}
                            and bool(rec.recipient_user_id)
                        )
                    )
                ):
                    continue
                if rcode not in reason_codes:
                    reason_codes.append(rcode)

            # 8. Verified sender identity
            checks["sender_identity"] = EligibilityCheckDetail(
                name="sender_identity",
                passed=sender_ok,
                reason_code=sender_reason,
                detail=sender_detail,
            )
            if not sender_ok and sender_reason and sender_reason not in reason_codes:
                reason_codes.append(sender_reason)

            # 9. Channel availability
            if norm_channel in {
                NotificationChannel.EMAIL.value,
                NotificationChannel.SMS.value,
            }:
                channel_available = bool(rec.authorized_destination)
            else:
                channel_available = bool(rec.recipient_user_id or rec.authorized_destination)

            checks["channel_availability"] = EligibilityCheckDetail(
                name="channel_availability",
                passed=channel_available,
                reason_code=None if channel_available else "CHANNEL_DESTINATION_MISSING",
                detail=f"Channel {norm_channel} destination availability.",
            )
            if not channel_available and "CHANNEL_DESTINATION_MISSING" not in reason_codes:
                reason_codes.append("CHANNEL_DESTINATION_MISSING")

            # 10. Bounce / complaint suppression
            is_suppressed = False
            if (
                norm_channel == NotificationChannel.EMAIL.value
                and rec.authorized_destination
            ):
                norm_dest = normalize_email(rec.authorized_destination)
                if norm_dest and norm_dest in suppressed_emails:
                    is_suppressed = True

            checks["bounce_complaint_suppression"] = EligibilityCheckDetail(
                name="bounce_complaint_suppression",
                passed=not is_suppressed,
                reason_code="EMAIL_SUPPRESSED_BOUNCE_OR_COMPLAINT" if is_suppressed else None,
                detail="Bounce and complaint suppression check.",
            )
            if is_suppressed and "EMAIL_SUPPRESSED_BOUNCE_OR_COMPLAINT" not in reason_codes:
                reason_codes.append("EMAIL_SUPPRESSED_BOUNCE_OR_COMPLAINT")

            # 11. Duplicate delivery prevention
            is_duplicate = False
            if notif_exists:
                if rec.guardian_profile_id and rec.guardian_profile_id in delivered_guardians:
                    is_duplicate = True
                elif rec.recipient_user_id and rec.recipient_user_id in delivered_users:
                    is_duplicate = True
                elif not delivered_guardians and not delivered_users:
                    is_duplicate = True

            checks["duplicate_delivery_prevention"] = EligibilityCheckDetail(
                name="duplicate_delivery_prevention",
                passed=not is_duplicate,
                reason_code="DUPLICATE_DELIVERY_PREVENTED" if is_duplicate else None,
                detail="Idempotency duplicate delivery prevention check.",
            )
            if is_duplicate and "DUPLICATE_DELIVERY_PREVENTED" not in reason_codes:
                reason_codes.append("DUPLICATE_DELIVERY_PREVENTED")

            is_eligible = len(reason_codes) == 0
            decision = RecipientEligibilityDecision(
                guardian_profile_id=rec.guardian_profile_id,
                recipient_user_id=rec.recipient_user_id,
                guardian_name=None,
                relationship_type=None,
                channel=norm_channel,
                eligible=is_eligible,
                decision_code="ELIGIBLE" if is_eligible else reason_codes[0],
                reason_codes=reason_codes,
                authorized_destination=rec.authorized_destination,
                sender_identity_id=sender_id if is_eligible else None,
                is_primary=False,
                checks=checks,
                resolved_recipient=rec,
            )
            all_decisions.append(decision)
            if is_eligible:
                eligible_decisions.append(decision)
            else:
                ineligible_decisions.append(decision)

        return NotificationEligibilityReport(
            school_id=school_id,
            student_id=student_id,
            event_type=event_type,
            channel=norm_channel,
            idempotency_key=idempotency_key,
            school_operational=school_ok,
            school_settings_enabled=school_settings_enabled,
            student_active=student_active,
            sender_identity_verified=sender_ok,
            sender_identity_id=sender_id,
            duplicate_delivery_prevented=any(
                "DUPLICATE_DELIVERY_PREVENTED" in d.reason_codes
                for d in ineligible_decisions
            ),
            school_block_reasons=school_block_reasons,
            eligible_recipients=eligible_decisions,
            ineligible_recipients=ineligible_decisions,
            all_decisions=all_decisions,
            resolution_result=resolution,
        )
