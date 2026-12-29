"""
Centralized Guardian Recipient Resolution & Preference Evaluation Service (Component 02B).

Read-only recipient authorization, email validation/ownership verification,
preference evaluation, and deduplication for the multi-tenant notification module.
Performs zero external network requests and never sends notifications.
"""

from __future__ import annotations

import enum
import re
import unicodedata
from typing import Dict, List, Optional, Set, Tuple

from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant_context import current_tenant_ctx, resolve_active_school_id
from app.models.email_verification import (
    EmailVerificationStatus,
    GuardianEmailVerification,
)
from app.models.notifications import (
    NotificationChannel,
    NotificationPreference,
    SchoolNotificationSetting,
)
from app.models.student_lifecycle import (
    GuardianPermission,
    GuardianProfile,
    GuardianRelationship,
    GuardianVerificationStatus,
    StudentGuardian,
    StudentLifecycleStatus,
    StudentProfile,
)
from app.models.user import User

EMAIL_REGEX = re.compile(
    r"^[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)
SYNTHETIC_EMAIL_SUFFIX = "@school.internal"


class RecipientEligibilityStatus(str, enum.Enum):
    ELIGIBLE = "ELIGIBLE"
    SUPPRESSED = "SUPPRESSED"
    EXCLUDED = "EXCLUDED"


class AuthorizationSource(str, enum.Enum):
    GUARDIAN_RELATIONSHIP = "GUARDIAN_RELATIONSHIP"
    STUDENT_GUARDIAN = "STUDENT_GUARDIAN"
    LEGACY_PARENT_ID = "LEGACY_PARENT_ID"
    NONE = "NONE"


class ResolvedNotificationRecipient(BaseModel):
    school_id: str
    student_id: str
    guardian_profile_id: Optional[str] = None
    recipient_user_id: Optional[str] = None
    authorized_destination: Optional[str] = None
    channel: str
    eligibility_status: RecipientEligibilityStatus
    authorization_source: AuthorizationSource
    suppression_reason: Optional[str] = None

    def __repr__(self) -> str:
        # Never expose raw email addresses / destination PII in logs or debug reprs.
        return (
            f"ResolvedNotificationRecipient(school_id={self.school_id!r}, "
            f"student_id={self.student_id!r}, "
            f"guardian_profile_id={self.guardian_profile_id!r}, "
            f"recipient_user_id={self.recipient_user_id!r}, "
            f"channel={self.channel!r}, "
            f"eligibility_status={self.eligibility_status.value!r}, "
            f"authorization_source={self.authorization_source.value!r}, "
            f"suppression_reason={self.suppression_reason!r})"
        )

    def __str__(self) -> str:
        return self.__repr__()


class RecipientResolutionResult(BaseModel):
    school_id: str
    student_id: str
    event_type: str
    channel: str
    eligible_recipients: List[ResolvedNotificationRecipient] = Field(default_factory=list)
    suppressed_recipients: List[ResolvedNotificationRecipient] = Field(default_factory=list)
    excluded_recipients: List[ResolvedNotificationRecipient] = Field(default_factory=list)


def normalize_email(raw_email: Optional[str]) -> Optional[str]:
    if raw_email is None:
        return None
    normalized = unicodedata.normalize("NFKC", raw_email).strip().lower()
    return normalized or None


def validate_email_address(raw_email: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Normalize and validate an email address; return (normalized_email, error_code)."""
    normalized = normalize_email(raw_email)
    if not normalized:
        return None, "EMAIL_MISSING"
    if normalized.endswith(SYNTHETIC_EMAIL_SUFFIX):
        return None, "EMAIL_SYNTHETIC_REJECTED"
    if len(normalized) > 254 or not EMAIL_REGEX.match(normalized):
        return None, "EMAIL_INVALID"
    return normalized, None


def _normalize_verification_status(raw_status: Optional[object]) -> str:
    if isinstance(raw_status, GuardianVerificationStatus):
        return raw_status.value
    text_val = str(raw_status or "").strip().upper()
    if "." in text_val:
        text_val = text_val.rsplit(".", 1)[-1]
    return text_val


# The school switch that must be on for each event family.
_FAMILY_SWITCHES = {
    "ATTENDANCE_LATE": "late_alerts_enabled",  # before ATTENDANCE: the first matching prefix wins
    "ATTENDANCE": "attendance_alerts_enabled",
    "FEE": "fee_reminders_enabled",
    "PAYMENT": "payment_confirmations_enabled",
    "HOMEWORK": "homework_alerts_enabled",
    "EXAM": "exam_alerts_enabled",
    "RESULT": "result_alerts_enabled",
    "ANNOUNCEMENT": "announcements_enabled",
}
# The guardian permission each family needs besides RECEIVE_NOTIFICATIONS, and its reason label.
# Fees and payments have their own payer rules below.
_FAMILY_PERMISSIONS = {
    "ATTENDANCE_LATE": ("VIEW_ATTENDANCE", "ATTENDANCE"),
    "ATTENDANCE": ("VIEW_ATTENDANCE", "ATTENDANCE"),
    "EXAM": ("VIEW_TIMETABLE", "TIMETABLE"),
    "RESULT": ("VIEW_MARKS", "MARKS"),
}


def _classify_event_family(event_type: str) -> str:
    ev = (event_type or "").strip().upper()
    return next((family for family in _FAMILY_SWITCHES if ev.startswith(family)), "GENERAL")


def _evaluate_school_settings(
    settings: Optional[SchoolNotificationSetting],
    channel: str,
    event_family: str,
) -> Optional[str]:
    """Return suppression reason if school-level settings disallow this channel/event."""
    if settings is None:
        return "SCHOOL_SETTINGS_MISSING"

    ch = channel.upper()
    if ch == NotificationChannel.EMAIL.value and not settings.email_enabled:
        return "SCHOOL_CHANNEL_DISABLED"
    if ch == NotificationChannel.SMS.value and not settings.sms_enabled:
        return "SCHOOL_CHANNEL_DISABLED"
    if ch == NotificationChannel.IN_APP.value and not settings.in_app_enabled:
        return "SCHOOL_CHANNEL_DISABLED"

    switch = _FAMILY_SWITCHES.get(event_family)
    if switch and not getattr(settings, switch):
        return "SCHOOL_EVENT_DISABLED"

    return None


def school_switch_reason(
    settings: Optional[SchoolNotificationSetting], channel: str, event_type: str,
) -> Optional[str]:
    """Why the school's own switches stop this event on this channel, or None."""
    return _evaluate_school_settings(settings, channel, _classify_event_family(event_type))


def _evaluate_recipient_preferences(
    prefs: List[NotificationPreference],
    recipient_user_id: Optional[str],
    guardian_profile_id: Optional[str],
) -> Optional[str]:
    """
    Evaluate preference rows scoped to (school_id, student_id/NULL, event_type/ALL, channel).
    Restrictive-wins precedence:
      1. Explicit suppression (`suppressed_at` or `suppressed_reason`)
      2. Explicit opt-out (`is_enabled is False`)
    """
    matching = [
        p
        for p in prefs
        if (recipient_user_id is not None and p.recipient_user_id == recipient_user_id)
        or (guardian_profile_id is not None and p.guardian_profile_id == guardian_profile_id)
    ]
    for pref in matching:
        if pref.suppressed_at is not None or (pref.suppressed_reason and pref.suppressed_reason.strip()):
            return (pref.suppressed_reason or "RECIPIENT_SUPPRESSED").strip()
    for pref in matching:
        if not pref.is_enabled:
            return "RECIPIENT_PREFERENCE_DISABLED"
    return None


def _validate_tenant_scope(school_id: Optional[str], session: AsyncSession) -> str:
    sid = school_id.strip() if isinstance(school_id, str) else ""
    if not sid:
        raise ValueError("Missing or invalid school_id: non-empty operational school_id is required.")

    active_school_id = resolve_active_school_id() or session.info.get("tenant_school_id")
    has_active_ctx = current_tenant_ctx.get() is not None or bool(active_school_id)
    if not has_active_ctx or not active_school_id or not str(active_school_id).strip():
        raise ValueError(
            "Missing active tenant context: recipient resolution requires an active bound school tenant."
        )

    if str(active_school_id).strip() != sid:
        raise ValueError(
            f"Cross-tenant recipient resolution rejected: requested school_id '{sid}' "
            f"does not match active tenant '{active_school_id}'."
        )
    return sid


class NotificationRecipientResolver:
    """
    Centralized read-only recipient resolution and preference evaluator.
    Operates strictly within the caller's bound PostgreSQL RLS tenant session.
    """

    @staticmethod
    async def resolve_recipients(
        session: AsyncSession,
        school_id: str,
        student_id: str,
        event_type: str,
        channel: str = NotificationChannel.EMAIL.value,
    ) -> RecipientResolutionResult:
        resolved_school_id = _validate_tenant_scope(school_id, session)
        clean_student_id = (student_id or "").strip()
        if not clean_student_id:
            raise ValueError("Missing student_id for recipient resolution.")

        norm_event = (event_type or "").strip().upper()
        if not norm_event:
            raise ValueError("Missing event_type for recipient resolution.")

        norm_channel = (channel or NotificationChannel.EMAIL.value).strip().upper()
        if norm_channel not in {c.value for c in NotificationChannel}:
            raise ValueError(f"Unsupported notification channel: {norm_channel!r}")

        event_family = _classify_event_family(norm_event)
        result = RecipientResolutionResult(
            school_id=resolved_school_id,
            student_id=clean_student_id,
            event_type=norm_event,
            channel=norm_channel,
        )

        # 1. Verify active same-school StudentProfile (protected by RLS + explicit school_id predicate)
        student_row = (
            await session.execute(
                select(
                    StudentProfile.id,
                    StudentProfile.lifecycle_status,
                    StudentProfile.parent_id,
                ).where(
                    StudentProfile.id == clean_student_id,
                    StudentProfile.school_id == resolved_school_id,
                )
            )
        ).first()

        if student_row is None:
            result.excluded_recipients.append(
                ResolvedNotificationRecipient(
                    school_id=resolved_school_id,
                    student_id=clean_student_id,
                    channel=norm_channel,
                    eligibility_status=RecipientEligibilityStatus.EXCLUDED,
                    authorization_source=AuthorizationSource.NONE,
                    suppression_reason="STUDENT_NOT_FOUND",
                )
            )
            return result

        student_status = str(student_row.lifecycle_status or "").upper()
        if "." in student_status:
            student_status = student_status.rsplit(".", 1)[-1]
        if student_status != StudentLifecycleStatus.ACTIVE.value:
            result.excluded_recipients.append(
                ResolvedNotificationRecipient(
                    school_id=resolved_school_id,
                    student_id=clean_student_id,
                    channel=norm_channel,
                    eligibility_status=RecipientEligibilityStatus.EXCLUDED,
                    authorization_source=AuthorizationSource.NONE,
                    suppression_reason="STUDENT_INACTIVE",
                )
            )
            return result

        # 2. Load school-level notification settings and matching preference rows
        school_settings = (
            await session.execute(
                select(SchoolNotificationSetting).where(
                    SchoolNotificationSetting.school_id == resolved_school_id
                )
            )
        ).scalar_one_or_none()
        school_suppression = _evaluate_school_settings(school_settings, norm_channel, event_family)

        pref_rows = list(
            (
                await session.execute(
                    select(NotificationPreference).where(
                        NotificationPreference.school_id == resolved_school_id,
                        NotificationPreference.channel == norm_channel,
                        NotificationPreference.event_type.in_([norm_event, "ALL"]),
                        or_(
                            NotificationPreference.student_id == clean_student_id,
                            NotificationPreference.student_id.is_(None),
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )

        # 3. Load Path 1: guardian_relationships + guardian_profiles + guardian_permissions
        gr_rows = (
            await session.execute(
                select(
                    GuardianRelationship.id.label("rel_id"),
                    GuardianRelationship.status.label("rel_status"),
                    GuardianRelationship.access_status.label("rel_access_status"),
                    GuardianRelationship.verification_status.label("rel_verification_status"),
                    GuardianRelationship.approved_by.label("rel_approved_by"),
                    GuardianRelationship.approved_at.label("rel_approved_at"),
                    GuardianRelationship.is_financial_payer.label("rel_is_financial_payer"),
                    GuardianProfile.id.label("gp_id"),
                    GuardianProfile.user_id.label("gp_user_id"),
                    GuardianProfile.relationship_contact_email.label("gp_email"),
                    User.email.label("user_email"),
                    User.is_active.label("user_is_active"),
                    User.account_status.label("user_account_status"),
                    User.user_type.label("user_type"),
                )
                .join(
                    GuardianProfile,
                    (GuardianRelationship.guardian_profile_id == GuardianProfile.id)
                    & (GuardianProfile.school_id == resolved_school_id),
                )
                .outerjoin(
                    User,
                    (GuardianProfile.user_id == User.id)
                    & (User.school_id == resolved_school_id),
                )
                .where(
                    GuardianRelationship.school_id == resolved_school_id,
                    GuardianRelationship.student_id == clean_student_id,
                )
                .order_by(
                    GuardianRelationship.is_primary_contact.desc(),
                    GuardianRelationship.created_at.asc(),
                )
            )
        ).all()

        rel_ids = [row.rel_id for row in gr_rows]
        perms_by_rel: Dict[str, Set[str]] = {rid: set() for rid in rel_ids}
        revoked_perms_by_rel: Dict[str, Set[str]] = {rid: set() for rid in rel_ids}
        if rel_ids:
            perm_rows = (
                await session.execute(
                    select(GuardianPermission).where(
                        GuardianPermission.school_id == resolved_school_id,
                        GuardianPermission.guardian_relationship_id.in_(rel_ids),
                    )
                )
            ).scalars().all()
            for perm in perm_rows:
                code = (perm.permission_code or "").strip().upper()
                if not code:
                    continue
                if perm.revoked_at is None:
                    perms_by_rel.setdefault(perm.guardian_relationship_id, set()).add(code)
                else:
                    revoked_perms_by_rel.setdefault(perm.guardian_relationship_id, set()).add(code)

        restricted_user_ids: Set[str] = set()
        restricted_emails: Set[str] = set()
        suppressed_email_reasons: Dict[str, str] = {}
        evaluated_user_ids: Set[str] = set()
        seen_eligible_destinations: Set[str] = set()
        pending_eligible_candidates: List[Tuple[str, Optional[str], str]] = []
        notification_accounts: dict[str, str] = {}

        # Bulk-load verified email ownership records for exact current emails in this school.
        verified_profile_emails: Set[Tuple[str, str]] = set()
        verified_user_emails: Set[Tuple[str, str]] = set()
        if norm_channel == NotificationChannel.EMAIL.value and gr_rows:
            gp_ids = [r.gp_id for r in gr_rows if r.gp_id]
            uid_ids = [r.gp_user_id for r in gr_rows if r.gp_user_id]
            identity_conds = []
            if gp_ids:
                identity_conds.append(GuardianEmailVerification.guardian_profile_id.in_(gp_ids))
            if uid_ids:
                identity_conds.append(GuardianEmailVerification.user_id.in_(uid_ids))
            if identity_conds:
                gev_rows = (
                    await session.execute(
                        select(
                            GuardianEmailVerification.guardian_profile_id,
                            GuardianEmailVerification.user_id,
                            GuardianEmailVerification.normalized_email,
                        ).where(
                            GuardianEmailVerification.school_id == resolved_school_id,
                            GuardianEmailVerification.status == EmailVerificationStatus.VERIFIED.value,
                            GuardianEmailVerification.revoked_at.is_(None),
                            or_(*identity_conds),
                        )
                    )
                ).all()
                for gp_id_val, uid_val, norm_em in gev_rows:
                    norm_clean = normalize_email(norm_em)
                    if not norm_clean:
                        continue
                    if gp_id_val:
                        verified_profile_emails.add((gp_id_val, norm_clean))
                    if uid_val:
                        verified_user_emails.add((uid_val, norm_clean))

        for row in gr_rows:
            if row.gp_user_id:
                evaluated_user_ids.add(row.gp_user_id)

            # Determine candidate normalized email for restriction tracking (even if suppressed/excluded)
            raw_candidates = [row.gp_email]
            if row.user_email is not None:
                raw_candidates.append(row.user_email)

            def _mark_restricted(
                user_id_val: Optional[str] = row.gp_user_id,
                candidates: List[Optional[str]] = raw_candidates,
            ) -> None:
                if user_id_val:
                    restricted_user_ids.add(user_id_val)
                for rc in candidates:
                    norm_rc = normalize_email(rc)
                    if norm_rc:
                        restricted_emails.add(norm_rc)

            # 3a. Relationship & access status checks
            rel_status = (row.rel_status or "").strip().upper()
            acc_status = (row.rel_access_status or "").strip().upper()
            ver_status = _normalize_verification_status(row.rel_verification_status)

            if rel_status != "ACTIVE":
                _mark_restricted()
                result.excluded_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        guardian_profile_id=row.gp_id,
                        recipient_user_id=row.gp_user_id,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.EXCLUDED,
                        authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                        suppression_reason="GUARDIAN_RELATIONSHIP_INACTIVE",
                    )
                )
                continue

            if acc_status != "ACTIVE":
                _mark_restricted()
                result.excluded_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        guardian_profile_id=row.gp_id,
                        recipient_user_id=row.gp_user_id,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.EXCLUDED,
                        authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                        suppression_reason="GUARDIAN_ACCESS_RESTRICTED",
                    )
                )
                continue

            if ver_status == GuardianVerificationStatus.REVOKED.value:
                _mark_restricted()
                result.excluded_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        guardian_profile_id=row.gp_id,
                        recipient_user_id=row.gp_user_id,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.EXCLUDED,
                        authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                        suppression_reason="GUARDIAN_RELATIONSHIP_REVOKED",
                    )
                )
                continue

            if ver_status == GuardianVerificationStatus.REJECTED.value:
                _mark_restricted()
                result.excluded_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        guardian_profile_id=row.gp_id,
                        recipient_user_id=row.gp_user_id,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.EXCLUDED,
                        authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                        suppression_reason="GUARDIAN_RELATIONSHIP_REJECTED",
                    )
                )
                continue

            if ver_status not in (
                GuardianVerificationStatus.OTP_VERIFIED.value,
                GuardianVerificationStatus.ADMIN_APPROVED.value,
            ):
                _mark_restricted()
                result.excluded_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        guardian_profile_id=row.gp_id,
                        recipient_user_id=row.gp_user_id,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.EXCLUDED,
                        authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                        suppression_reason="GUARDIAN_RELATIONSHIP_UNVERIFIED",
                    )
                )
                continue

            # If linked to a User account, ensure user belongs to same school and is active
            if row.gp_user_id is not None:
                if (
                    row.user_email is None
                    or not row.user_is_active
                    or (row.user_account_status or "ACTIVE").upper() != "ACTIVE"
                ):
                    _mark_restricted()
                    result.excluded_recipients.append(
                        ResolvedNotificationRecipient(
                            school_id=resolved_school_id,
                            student_id=clean_student_id,
                            guardian_profile_id=row.gp_id,
                            recipient_user_id=row.gp_user_id,
                            channel=norm_channel,
                            eligibility_status=RecipientEligibilityStatus.EXCLUDED,
                            authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                            suppression_reason="RECIPIENT_USER_INACTIVE",
                        )
                    )
                    continue

            # 3b. Guardian permissions evaluation (explicit permissions only; missing != granted)
            active_perms = perms_by_rel.get(row.rel_id, set())
            revoked_perms = revoked_perms_by_rel.get(row.rel_id, set())

            if "RECEIVE_NOTIFICATIONS" not in active_perms:
                _mark_restricted()
                reason = (
                    "NOTIFICATION_PERMISSION_REVOKED"
                    if "RECEIVE_NOTIFICATIONS" in revoked_perms
                    else "MISSING_NOTIFICATION_PERMISSION"
                )
                result.suppressed_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        guardian_profile_id=row.gp_id,
                        recipient_user_id=row.gp_user_id,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                        authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                        suppression_reason=reason,
                    )
                )
                continue

            permission, label = _FAMILY_PERMISSIONS.get(event_family, (None, ""))
            if permission and permission not in active_perms:
                _mark_restricted()
                reason = (
                    f"{label}_PERMISSION_REVOKED"
                    if permission in revoked_perms
                    else f"MISSING_{label}_PERMISSION"
                )
                result.suppressed_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        guardian_profile_id=row.gp_id,
                        recipient_user_id=row.gp_user_id,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                        authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                        suppression_reason=reason,
                    )
                )
                continue

            if event_family in ("FEE", "PAYMENT"):
                if "VIEW_FEES" not in active_perms:
                    _mark_restricted()
                    reason = (
                        "FEE_PERMISSION_REVOKED"
                        if "VIEW_FEES" in revoked_perms
                        else "MISSING_FEE_PERMISSION"
                    )
                    result.suppressed_recipients.append(
                        ResolvedNotificationRecipient(
                            school_id=resolved_school_id,
                            student_id=clean_student_id,
                            guardian_profile_id=row.gp_id,
                            recipient_user_id=row.gp_user_id,
                            channel=norm_channel,
                            eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                            authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                            suppression_reason=reason,
                        )
                    )
                    continue

                if "NO_PAYER" in active_perms or "NO_FINANCIAL" in active_perms:
                    _mark_restricted()
                    result.suppressed_recipients.append(
                        ResolvedNotificationRecipient(
                            school_id=resolved_school_id,
                            student_id=clean_student_id,
                            guardian_profile_id=row.gp_id,
                            recipient_user_id=row.gp_user_id,
                            channel=norm_channel,
                            eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                            authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                            suppression_reason="FINANCIAL_PAYER_RESTRICTED",
                        )
                    )
                    continue

                effective_payer = (
                    bool(row.rel_is_financial_payer)
                    or ("FINANCIAL_PAYER" in active_perms)
                    or ("PAY_FEES" in active_perms)
                )
                if not effective_payer:
                    _mark_restricted()
                    result.suppressed_recipients.append(
                        ResolvedNotificationRecipient(
                            school_id=resolved_school_id,
                            student_id=clean_student_id,
                            guardian_profile_id=row.gp_id,
                            recipient_user_id=row.gp_user_id,
                            channel=norm_channel,
                            eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                            authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                            suppression_reason="NOT_FINANCIAL_PAYER",
                        )
                    )
                    continue

            # 3c. Email selection, validation, and ownership verification
            if norm_channel == NotificationChannel.EMAIL.value:
                selected_email = None
                email_error = "EMAIL_MISSING"
                for candidate in (row.gp_email, row.user_email):
                    if candidate is None or not str(candidate).strip():
                        continue
                    valid_email, err = validate_email_address(candidate)
                    if valid_email is not None:
                        selected_email = valid_email
                        email_error = None
                        break
                    email_error = err

                if selected_email is None:
                    result.suppressed_recipients.append(
                        ResolvedNotificationRecipient(
                            school_id=resolved_school_id,
                            student_id=clean_student_id,
                            guardian_profile_id=row.gp_id,
                            recipient_user_id=row.gp_user_id,
                            channel=norm_channel,
                            eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                            authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                            suppression_reason=email_error or "EMAIL_MISSING",
                        )
                    )
                    continue

                # Email ownership check: require an active VERIFIED GuardianEmailVerification record
                # matching this school, guardian identity, and exact current normalized email.
                # Relationship approval (ADMIN_APPROVED), phone OTP, and account creation do NOT grant email ownership.
                is_email_verified = (row.gp_id, selected_email) in verified_profile_emails or (
                    row.gp_user_id is not None and (row.gp_user_id, selected_email) in verified_user_emails
                )
                if not is_email_verified:
                    result.suppressed_recipients.append(
                        ResolvedNotificationRecipient(
                            school_id=resolved_school_id,
                            student_id=clean_student_id,
                            guardian_profile_id=row.gp_id,
                            recipient_user_id=row.gp_user_id,
                            channel=norm_channel,
                            eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                            authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                            suppression_reason="EMAIL_NOT_VERIFIED",
                        )
                    )
                    continue

                # 3d. School and recipient preference evaluation
                if school_suppression:
                    suppressed_email_reasons.setdefault(selected_email, school_suppression)
                    result.suppressed_recipients.append(
                        ResolvedNotificationRecipient(
                            school_id=resolved_school_id,
                            student_id=clean_student_id,
                            guardian_profile_id=row.gp_id,
                            recipient_user_id=row.gp_user_id,
                            authorized_destination=selected_email,
                            channel=norm_channel,
                            eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                            authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                            suppression_reason=school_suppression,
                        )
                    )
                    continue

                pref_suppression = _evaluate_recipient_preferences(
                    pref_rows,
                    recipient_user_id=row.gp_user_id,
                    guardian_profile_id=row.gp_id,
                )
                if pref_suppression:
                    suppressed_email_reasons.setdefault(selected_email, pref_suppression)
                    result.suppressed_recipients.append(
                        ResolvedNotificationRecipient(
                            school_id=resolved_school_id,
                            student_id=clean_student_id,
                            guardian_profile_id=row.gp_id,
                            recipient_user_id=row.gp_user_id,
                            authorized_destination=selected_email,
                            channel=norm_channel,
                            eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                            authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                            suppression_reason=pref_suppression,
                        )
                    )
                    continue

                pending_eligible_candidates.append((row.gp_id, row.gp_user_id, selected_email))
            else:
                # Non-EMAIL channel preference/school evaluation (no SMS/Push sending implemented)
                if school_suppression:
                    result.suppressed_recipients.append(
                        ResolvedNotificationRecipient(
                            school_id=resolved_school_id,
                            student_id=clean_student_id,
                            guardian_profile_id=row.gp_id,
                            recipient_user_id=row.gp_user_id,
                            channel=norm_channel,
                            eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                            authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                            suppression_reason=school_suppression,
                        )
                    )
                    continue

                pref_suppression = _evaluate_recipient_preferences(
                    pref_rows,
                    recipient_user_id=row.gp_user_id,
                    guardian_profile_id=row.gp_id,
                )
                if pref_suppression:
                    result.suppressed_recipients.append(
                        ResolvedNotificationRecipient(
                            school_id=resolved_school_id,
                            student_id=clean_student_id,
                            guardian_profile_id=row.gp_id,
                            recipient_user_id=row.gp_user_id,
                            channel=norm_channel,
                            eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                            authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                            suppression_reason=pref_suppression,
                        )
                    )
                    continue

                if (
                    norm_channel in (NotificationChannel.IN_APP.value, NotificationChannel.PUSH.value)
                    and event_family in {"ATTENDANCE", "PAYMENT"}
                    and row.gp_user_id
                    and (row.user_type or "").lower() == "parent"
                ):
                    notification_accounts.setdefault(row.gp_user_id, row.gp_id)
                    continue

                result.suppressed_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        guardian_profile_id=row.gp_id,
                        recipient_user_id=row.gp_user_id,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                        authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                        suppression_reason="CHANNEL_DESTINATION_RESOLUTION_NOT_SUPPORTED_IN_02B",
                    )
                )

        # 3e. Finalize eligible email recipients after evaluating ALL restrictions/suppressions
        for gp_id, gp_user_id, selected_email in pending_eligible_candidates:
            if selected_email in restricted_emails:
                result.excluded_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        guardian_profile_id=gp_id,
                        recipient_user_id=gp_user_id,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.EXCLUDED,
                        authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                        suppression_reason="RESTRICTED_CONFLICTING_GUARDIAN_RECORD",
                    )
                )
                continue
            if selected_email in suppressed_email_reasons:
                result.suppressed_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        guardian_profile_id=gp_id,
                        recipient_user_id=gp_user_id,
                        authorized_destination=selected_email,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                        authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                        suppression_reason=suppressed_email_reasons[selected_email],
                    )
                )
                continue
            if selected_email in seen_eligible_destinations:
                continue

            seen_eligible_destinations.add(selected_email)
            result.eligible_recipients.append(
                ResolvedNotificationRecipient(
                    school_id=resolved_school_id,
                    student_id=clean_student_id,
                    guardian_profile_id=gp_id,
                    recipient_user_id=gp_user_id,
                    authorized_destination=selected_email,
                    channel=norm_channel,
                    eligibility_status=RecipientEligibilityStatus.ELIGIBLE,
                    authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                )
            )

        # 4. Inspect Path 2: student_guardians (never allow bypass of Path 1 restrictions)
        sg_rows = (
            await session.execute(
                select(
                    StudentGuardian.guardian_user_id,
                    StudentGuardian.access_status,
                )
                .join(
                    User,
                    (StudentGuardian.guardian_user_id == User.id)
                    & (User.school_id == resolved_school_id),
                )
                .where(
                    StudentGuardian.school_id == resolved_school_id,
                    StudentGuardian.student_id == clean_student_id,
                )
            )
        ).all()

        for uid, sg_access_status in sg_rows:
            if uid in restricted_user_ids:
                result.excluded_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        recipient_user_id=uid,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.EXCLUDED,
                        authorization_source=AuthorizationSource.STUDENT_GUARDIAN,
                        suppression_reason="LEGACY_BYPASS_BLOCKED",
                    )
                )
                continue

            if uid in evaluated_user_ids:
                continue

            evaluated_user_ids.add(uid)
            if (sg_access_status or "").strip().upper() != "ACTIVE":
                restricted_user_ids.add(uid)
                result.excluded_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        recipient_user_id=uid,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.EXCLUDED,
                        authorization_source=AuthorizationSource.STUDENT_GUARDIAN,
                        suppression_reason="GUARDIAN_ACCESS_RESTRICTED",
                    )
                )
                continue

            # student_guardians lacks GuardianPermission / email ownership verification metadata;
            # never treat missing permissions or unverified email ownership as granted.
            result.suppressed_recipients.append(
                ResolvedNotificationRecipient(
                    school_id=resolved_school_id,
                    student_id=clean_student_id,
                    recipient_user_id=uid,
                    channel=norm_channel,
                    eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                    authorization_source=AuthorizationSource.STUDENT_GUARDIAN,
                    suppression_reason="MISSING_NOTIFICATION_PERMISSION",
                )
            )

        # 5. Inspect Path 3: legacy student_profiles.parent_id
        if student_row.parent_id:
            legacy_uid = student_row.parent_id
            if legacy_uid in restricted_user_ids:
                result.excluded_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        recipient_user_id=legacy_uid,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.EXCLUDED,
                        authorization_source=AuthorizationSource.LEGACY_PARENT_ID,
                        suppression_reason="LEGACY_BYPASS_BLOCKED",
                    )
                )
            elif legacy_uid not in evaluated_user_ids:
                evaluated_user_ids.add(legacy_uid)
                result.suppressed_recipients.append(
                    ResolvedNotificationRecipient(
                        school_id=resolved_school_id,
                        student_id=clean_student_id,
                        recipient_user_id=legacy_uid,
                        channel=norm_channel,
                        eligibility_status=RecipientEligibilityStatus.SUPPRESSED,
                        authorization_source=AuthorizationSource.LEGACY_PARENT_ID,
                        suppression_reason="MISSING_NOTIFICATION_PERMISSION",
                    )
                )

        for account, profile in notification_accounts.items():
            if account not in restricted_user_ids:
                result.eligible_recipients.append(ResolvedNotificationRecipient(
                    school_id=resolved_school_id,
                    student_id=clean_student_id,
                    guardian_profile_id=profile,
                    recipient_user_id=account,
                    channel=norm_channel,
                    eligibility_status=RecipientEligibilityStatus.ELIGIBLE,
                    authorization_source=AuthorizationSource.GUARDIAN_RELATIONSHIP,
                ))
        return result
