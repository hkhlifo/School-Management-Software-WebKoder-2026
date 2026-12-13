"""
Verification Reminder Service (Component 02D.3).

Prepares durable automatic email verification reminder intents (+3 days first,
+7 days final, max 2) using `notification_outbox`, atomic school quota
reservation, and database-backed idempotency. Never sends real emails and
never starts background schedulers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.email_verification import (
    DeliveryOutcomeState,
    EmailSuppression,
    EmailVerificationInvitation,
    EmailVerificationReminder,
    EmailVerificationStatus,
    GuardianEmailVerification,
    InvitationStatus,
    ReminderStatus,
    generate_evr_id,
)
from app.models.notifications import (
    NotificationOutbox,
    OutboxStatus,
    generate_nout_id,
)
from app.models.student_lifecycle import (
    GuardianProfile,
    GuardianRelationship,
    GuardianVerificationStatus,
)
from app.models.user import User
from app.services.bulk_email_verification_service import (
    SchoolEmailVerificationConfig,
    _normalize_ver_status,
    _require_explicit_school_id,
)
from app.services.email_verification_quota_service import SchoolQuotaService
from app.services.notification_recipient_resolver import normalize_email

FIRST_REMINDER_DELAY_DAYS = 3
FINAL_REMINDER_DELAY_DAYS = 7
MAX_AUTOMATIC_REMINDERS = 2


@dataclass(frozen=True)
class ReminderScheduleResult:
    school_id: str
    evaluated_invitations: int
    reminders_created: int
    reminders_skipped_suppressed: int
    reminders_cancelled: int
    reminders_deferred_quota: int
    next_invitation_id: str | None = None


class VerificationReminderService:
    """Durable reminder intent scheduler/preparer (zero external sending)."""

    @staticmethod
    async def schedule_due_reminders(
        session: AsyncSession,
        *,
        school_id: str,
        now: Optional[datetime] = None,
        actor_user_id: Optional[str] = None,
        enforce_quota: bool = True,
        limit: int | None = None,
        after_invitation_id: str | None = None,
    ) -> ReminderScheduleResult:
        """
        Evaluate provider-accepted invitations and enqueue due reminders #1 (+3d) and #2 (+7d).

        Never creates reminders for invitations without `provider_accepted_at` or with
        `UNKNOWN_OUTCOME`, skips bounced/suppressed emails, and cancels reminders if the
        guardian is already verified, restricted, or changed email.
        """
        clean_school_id = _require_explicit_school_id(school_id)
        if limit is not None and not 1 <= limit <= 500:
            raise ValueError("Reminder batch limit must be between 1 and 500")
        if after_invitation_id is not None and limit is None:
            raise ValueError("A reminder batch limit is required with a cursor")
        ref_now = now or datetime.now(timezone.utc)
        cfg = await SchoolEmailVerificationConfig.resolve(session, clean_school_id)

        # Only invitations explicitly accepted by provider (or delivered) are eligible for reminders
        invitation_query = select(EmailVerificationInvitation).where(
            EmailVerificationInvitation.school_id == clean_school_id,
            EmailVerificationInvitation.status == InvitationStatus.SENT.value,
            EmailVerificationInvitation.provider_accepted_at.is_not(None),
            EmailVerificationInvitation.delivery_outcome.in_(
                [DeliveryOutcomeState.ACCEPTED_BY_PROVIDER.value, DeliveryOutcomeState.DELIVERED.value]
            ),
            EmailVerificationInvitation.provider_accepted_at <= ref_now - timedelta(days=FIRST_REMINDER_DELAY_DAYS),
        )
        if limit is None:
            invitation_query = invitation_query.order_by(EmailVerificationInvitation.provider_accepted_at)
        else:
            if after_invitation_id is not None:
                invitation_query = invitation_query.where(EmailVerificationInvitation.id > after_invitation_id)
            invitation_query = invitation_query.order_by(EmailVerificationInvitation.id).limit(limit + 1)
        inv_rows = list((await session.scalars(invitation_query)).all())
        next_invitation_id = None
        if limit is not None and len(inv_rows) > limit:
            inv_rows = inv_rows[:limit]
            next_invitation_id = inv_rows[-1].id

        if not inv_rows:
            return ReminderScheduleResult(
                school_id=clean_school_id,
                evaluated_invitations=0,
                reminders_created=0,
                reminders_skipped_suppressed=0,
                reminders_cancelled=0,
                reminders_deferred_quota=0,
                next_invitation_id=next_invitation_id,
            )

        inv_ids = [inv.id for inv in inv_rows]
        gp_ids = [inv.guardian_profile_id for inv in inv_rows if inv.guardian_profile_id]

        # Existing reminders for these invitations
        existing_rem_rows = (
            await session.execute(
                select(
                    EmailVerificationReminder.invitation_id,
                    EmailVerificationReminder.reminder_number,
                ).where(
                    EmailVerificationReminder.school_id == clean_school_id,
                    EmailVerificationReminder.invitation_id.in_(inv_ids),
                )
            )
        ).all()
        existing_by_inv: Dict[str, Set[int]] = {}
        for iid, rnum in existing_rem_rows:
            existing_by_inv.setdefault(iid, set()).add(int(rnum))

        # Active suppressions
        suppression_query = select(EmailSuppression.normalized_email).where(
            EmailSuppression.school_id == clean_school_id,
            EmailSuppression.is_active.is_(True),
        )
        sup_rows = (await session.scalars(suppression_query)).all()
        suppressed_emails = {
            em for em in (normalize_email(raw) for raw in sup_rows) if em
        }

        # Verified email ownership records
        verified_pairs: Set[Tuple[Optional[str], Optional[str], str]] = set()
        if gp_ids:
            ver_rows = (
                await session.execute(
                    select(
                        GuardianEmailVerification.guardian_profile_id,
                        GuardianEmailVerification.user_id,
                        GuardianEmailVerification.normalized_email,
                    ).where(
                        GuardianEmailVerification.school_id == clean_school_id,
                        GuardianEmailVerification.status == EmailVerificationStatus.VERIFIED.value,
                        GuardianEmailVerification.revoked_at.is_(None),
                        GuardianEmailVerification.guardian_profile_id.in_(gp_ids),
                    )
                )
            ).all()
            for gp_v, u_v, em_v in ver_rows:
                norm_em = normalize_email(em_v)
                if norm_em:
                    verified_pairs.add((gp_v, u_v, norm_em))

        # Current guardian profile & relationship state
        rel_rows = []
        if gp_ids:
            rel_rows = (
                await session.execute(
                    select(
                        GuardianProfile.id.label("gp_id"),
                        GuardianProfile.user_id.label("gp_user_id"),
                        GuardianProfile.relationship_contact_email.label("gp_email"),
                        User.email.label("user_email"),
                        User.is_active.label("user_is_active"),
                        User.account_status.label("user_account_status"),
                        GuardianRelationship.status.label("rel_status"),
                        GuardianRelationship.access_status.label("rel_access_status"),
                        GuardianRelationship.verification_status.label("rel_verification_status"),
                    )
                    .select_from(GuardianRelationship)
                    .join(
                        GuardianProfile,
                        and_(
                            GuardianRelationship.guardian_profile_id == GuardianProfile.id,
                            GuardianProfile.school_id == clean_school_id,
                        ),
                    )
                    .outerjoin(
                        User,
                        and_(
                            GuardianProfile.user_id == User.id,
                            User.school_id == clean_school_id,
                        ),
                    )
                    .where(
                        GuardianRelationship.school_id == clean_school_id,
                        GuardianProfile.id.in_(gp_ids),
                    )
                )
            ).all()

        rel_by_gp: Dict[str, List] = {}
        for rr in rel_rows:
            rel_by_gp.setdefault(rr.gp_id, []).append(rr)

        due_to_create: List[Tuple[EmailVerificationInvitation, int, datetime]] = []
        skipped_suppressed = 0
        cancelled_count = 0

        for inv in inv_rows:
            accepted_at = inv.provider_accepted_at
            if accepted_at is None:
                continue
            if accepted_at.tzinfo is None:
                accepted_at = accepted_at.replace(tzinfo=timezone.utc)

            norm_inv_email = normalize_email(inv.normalized_email) or inv.normalized_email

            # Check if verified -> mark invitation verified and cancel any open reminders
            is_verified = any(
                em == norm_inv_email
                and (
                    (inv.guardian_profile_id and gp_v == inv.guardian_profile_id)
                    or (inv.user_id and u_v == inv.user_id)
                )
                for gp_v, u_v, em in verified_pairs
            )
            if is_verified:
                inv.status = InvitationStatus.VERIFIED.value
                inv.verified_at = inv.verified_at or ref_now
                cancelled_count += await VerificationReminderService.cancel_reminders_for_invitation(
                    session,
                    school_id=clean_school_id,
                    invitation_id=inv.id,
                    reason="VERIFIED",
                    now=ref_now,
                )
                continue

            # Check if guardian restricted, inactive, or email changed
            gp_rels = rel_by_gp.get(inv.guardian_profile_id or "", [])
            restricted_or_changed = not gp_rels
            if gp_rels:
                first = gp_rels[0]
                if first.gp_user_id is not None and (
                    not first.user_is_active
                    or str(first.user_account_status or "ACTIVE").upper() != "ACTIVE"
                ):
                    restricted_or_changed = True
                has_active_rel = False
                for r in gp_rels:
                    if _normalize_ver_status(r.rel_verification_status) in (
                        GuardianVerificationStatus.REVOKED.value,
                        GuardianVerificationStatus.REJECTED.value,
                    ) or str(r.rel_access_status or "").upper() != "ACTIVE":
                        restricted_or_changed = True
                        break
                    if str(r.rel_status or "").upper() == "ACTIVE":
                        has_active_rel = True
                if not has_active_rel:
                    restricted_or_changed = True

                raw_cur = (
                    first.gp_email
                    if (first.gp_email is not None and str(first.gp_email).strip())
                    else first.user_email
                )
                if normalize_email(raw_cur) != norm_inv_email:
                    restricted_or_changed = True

            if restricted_or_changed:
                inv.status = InvitationStatus.CANCELLED.value
                inv.failure_reason = inv.failure_reason or "GUARDIAN_RESTRICTED_OR_EMAIL_CHANGED"
                cancelled_count += await VerificationReminderService.cancel_reminders_for_invitation(
                    session,
                    school_id=clean_school_id,
                    invitation_id=inv.id,
                    reason="GUARDIAN_RESTRICTED_OR_EMAIL_CHANGED",
                    now=ref_now,
                )
                continue

            # Skip permanently bounced or suppressed email addresses
            if norm_inv_email in suppressed_emails:
                skipped_suppressed += 1
                cancelled_count += await VerificationReminderService.cancel_reminders_for_invitation(
                    session,
                    school_id=clean_school_id,
                    invitation_id=inv.id,
                    reason="EMAIL_SUPPRESSED",
                    now=ref_now,
                )
                continue

            sent_nums = existing_by_inv.get(inv.id, set())
            if len(sent_nums) >= MAX_AUTOMATIC_REMINDERS:
                continue

            if 1 not in sent_nums:
                sched_1 = accepted_at + timedelta(days=FIRST_REMINDER_DELAY_DAYS)
                if ref_now >= sched_1:
                    due_to_create.append((inv, 1, sched_1))
                    continue

            if 1 in sent_nums and 2 not in sent_nums:
                sched_2 = accepted_at + timedelta(days=FINAL_REMINDER_DELAY_DAYS)
                if ref_now >= sched_2:
                    due_to_create.append((inv, 2, sched_2))

        if not due_to_create:
            await session.flush()
            return ReminderScheduleResult(
                school_id=clean_school_id,
                evaluated_invitations=len(inv_rows),
                reminders_created=0,
                reminders_skipped_suppressed=skipped_suppressed,
                reminders_cancelled=cancelled_count,
                reminders_deferred_quota=0,
                next_invitation_id=next_invitation_id,
            )

        granted_list = due_to_create
        deferred_quota = 0
        reservation = None
        if enforce_quota:
            reservation = await SchoolQuotaService.reserve_quota(
                session,
                school_id=clean_school_id,
                requested_count=len(due_to_create),
                daily_limit=cfg.bulk_daily_invitation_quota,
                quota_date=ref_now.date(),
                allow_partial=True,
            )
            granted_list = due_to_create[: reservation.granted]
            deferred_quota = reservation.deferred

        created_count = 0
        for inv, r_num, sched_for in granted_list:
            rem_id = generate_evr_id()
            rem_idemp = f"evr:{clean_school_id}:{inv.id}:r{r_num}"
            won = (
                await session.execute(
                    pg_insert(EmailVerificationReminder)
                    .values(
                        id=rem_id,
                        school_id=clean_school_id,
                        invitation_id=inv.id,
                        guardian_profile_id=inv.guardian_profile_id,
                        user_id=inv.user_id,
                        normalized_email=inv.normalized_email,
                        reminder_number=r_num,
                        scheduled_for=sched_for,
                        status=ReminderStatus.PENDING.value,
                        idempotency_key=rem_idemp,
                        created_at=ref_now,
                        updated_at=ref_now,
                    )
                    .on_conflict_do_nothing()
                    .returning(EmailVerificationReminder.id)
                )
            ).first()
            if won is None:
                continue

            nout_id = generate_nout_id()
            await session.execute(
                pg_insert(NotificationOutbox)
                .values(
                    id=nout_id,
                    school_id=clean_school_id,
                    event_type="EMAIL_VERIFICATION_REMINDER",
                    aggregate_type="email_verification_reminder",
                    aggregate_id=rem_id,
                    idempotency_key=f"evr-outbox:{rem_id}",
                    payload_json={
                        "reminder_id": rem_id,
                        "invitation_id": inv.id,
                        "guardian_profile_id": inv.guardian_profile_id,
                        "reminder_number": r_num,
                        "schema_version": 1,
                    },
                    status=OutboxStatus.PENDING.value,
                    attempt_count=0,
                    max_attempts=5,
                    available_at=ref_now,
                    created_by_user_id=actor_user_id,
                    created_at=ref_now,
                    updated_at=ref_now,
                )
                .on_conflict_do_nothing()
            )
            await session.execute(
                update(EmailVerificationReminder)
                .where(
                    EmailVerificationReminder.school_id == clean_school_id,
                    EmailVerificationReminder.id == rem_id,
                )
                .values(outbox_id=nout_id, updated_at=ref_now)
            )
            created_count += 1

        if reservation is not None:
            unused = max(0, reservation.granted - created_count)
            await SchoolQuotaService.commit_and_release_unused(
                session,
                school_id=clean_school_id,
                quota_date=reservation.quota_date,
                consumed_count=created_count,
                unused_count=unused,
            )

        await session.flush()
        return ReminderScheduleResult(
            school_id=clean_school_id,
            evaluated_invitations=len(inv_rows),
            reminders_created=created_count,
            reminders_skipped_suppressed=skipped_suppressed,
            reminders_cancelled=cancelled_count,
            reminders_deferred_quota=deferred_quota,
            next_invitation_id=next_invitation_id,
        )

    @staticmethod
    async def cancel_reminders_for_invitation(
        session: AsyncSession,
        *,
        school_id: str,
        invitation_id: str,
        reason: str,
        now: Optional[datetime] = None,
    ) -> int:
        clean_school_id = _require_explicit_school_id(school_id)
        ref_now = now or datetime.now(timezone.utc)
        res = await session.execute(
            update(EmailVerificationReminder)
            .where(
                EmailVerificationReminder.school_id == clean_school_id,
                EmailVerificationReminder.invitation_id == invitation_id,
                EmailVerificationReminder.status.in_(
                    [ReminderStatus.PENDING.value, ReminderStatus.PROCESSING.value]
                ),
            )
            .values(
                status=ReminderStatus.CANCELLED.value,
                cancel_reason=reason[:100],
                cancelled_at=ref_now,
                updated_at=ref_now,
            )
        )
        return int(res.rowcount or 0)

    @staticmethod
    async def cancel_reminders_for_guardian(
        session: AsyncSession,
        *,
        school_id: str,
        guardian_profile_id: Optional[str] = None,
        user_id: Optional[str] = None,
        reason: str = "CANCELLED",
        now: Optional[datetime] = None,
    ) -> int:
        clean_school_id = _require_explicit_school_id(school_id)
        if not guardian_profile_id and not user_id:
            return 0
        ref_now = now or datetime.now(timezone.utc)
        conds = []
        if guardian_profile_id:
            conds.append(EmailVerificationReminder.guardian_profile_id == guardian_profile_id)
        if user_id:
            conds.append(EmailVerificationReminder.user_id == user_id)

        res = await session.execute(
            update(EmailVerificationReminder)
            .where(
                EmailVerificationReminder.school_id == clean_school_id,
                or_(*conds),
                EmailVerificationReminder.status.in_(
                    [ReminderStatus.PENDING.value, ReminderStatus.PROCESSING.value]
                ),
            )
            .values(
                status=ReminderStatus.CANCELLED.value,
                cancel_reason=reason[:100],
                cancelled_at=ref_now,
                updated_at=ref_now,
            )
        )
        return int(res.rowcount or 0)
