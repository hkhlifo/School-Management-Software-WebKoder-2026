"""
Atomic Per-School Email Verification Quota Service (Component 02D.3).

Uses PostgreSQL row-level locking (`SELECT ... FOR UPDATE`) on
`school_email_verification_quotas` to prevent concurrent bulk jobs, admission
invitations, and verification reminders from exceeding per-school daily limits.
Supports reservation, unused-unit release, and safe deferred accounting.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.email_verification import (
    SchoolEmailVerificationQuota,
    generate_evq_id,
)


@dataclass(frozen=True)
class QuotaReservation:
    school_id: str
    quota_date: date
    daily_limit: int
    requested: int
    granted: int
    deferred: int
    remaining_after: int


class SchoolQuotaService:
    """Transactional PostgreSQL quota reservation and release helper."""

    @staticmethod
    async def reserve_quota(
        session: AsyncSession,
        *,
        school_id: str,
        requested_count: int,
        daily_limit: int,
        quota_date: Optional[date] = None,
        allow_partial: bool = True,
    ) -> QuotaReservation:
        qdate = quota_date or datetime.now(timezone.utc).date()
        clean_req = max(0, int(requested_count))
        clean_limit = max(0, int(daily_limit))

        now = datetime.now(timezone.utc)
        await session.execute(
            pg_insert(SchoolEmailVerificationQuota)
            .values(
                id=generate_evq_id(),
                school_id=school_id,
                quota_date=qdate,
                daily_limit=clean_limit,
                reserved_count=0,
                consumed_count=0,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(constraint="uq_evq_school_date")
        )

        row = (
            await session.execute(
                select(SchoolEmailVerificationQuota)
                .where(
                    SchoolEmailVerificationQuota.school_id == school_id,
                    SchoolEmailVerificationQuota.quota_date == qdate,
                )
                .with_for_update()
            )
        ).scalar_one()

        row.daily_limit = clean_limit
        available = max(0, clean_limit - int(row.reserved_count))
        if clean_req == 0:
            granted = 0
        elif allow_partial:
            granted = min(clean_req, available)
        else:
            granted = clean_req if available >= clean_req else 0

        row.reserved_count = int(row.reserved_count) + granted
        row.updated_at = now
        await session.flush()

        return QuotaReservation(
            school_id=school_id,
            quota_date=qdate,
            daily_limit=clean_limit,
            requested=clean_req,
            granted=granted,
            deferred=clean_req - granted,
            remaining_after=max(0, available - granted),
        )

    @staticmethod
    async def commit_and_release_unused(
        session: AsyncSession,
        *,
        school_id: str,
        quota_date: date,
        consumed_count: int,
        unused_count: int = 0,
    ) -> None:
        clean_consumed = max(0, int(consumed_count))
        clean_unused = max(0, int(unused_count))
        if clean_consumed == 0 and clean_unused == 0:
            return

        row = (
            await session.execute(
                select(SchoolEmailVerificationQuota)
                .where(
                    SchoolEmailVerificationQuota.school_id == school_id,
                    SchoolEmailVerificationQuota.quota_date == quota_date,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None:
            return

        row.consumed_count = int(row.consumed_count) + clean_consumed
        new_reserved = int(row.reserved_count) - clean_unused
        row.reserved_count = max(int(row.consumed_count), new_reserved)
        row.updated_at = datetime.now(timezone.utc)
        await session.flush()

    @staticmethod
    async def release_reservation(
        session: AsyncSession,
        *,
        school_id: str,
        quota_date: date,
        count: int,
    ) -> None:
        await SchoolQuotaService.commit_and_release_unused(
            session,
            school_id=school_id,
            quota_date=quota_date,
            consumed_count=0,
            unused_count=count,
        )
