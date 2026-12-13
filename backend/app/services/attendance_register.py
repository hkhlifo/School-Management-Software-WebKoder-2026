"""School-scoped daily attendance register state and locking."""

from datetime import date

from fastapi import HTTPException
from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.principal import AttendanceSession, StudentAttendanceRecord
from app.models.student_lifecycle import StudentEnrollment

ATTENDANCE_CREDIT = {"PRESENT": 1.0, "ABSENT": 0.0, "LATE": 0.5, "EXCUSED": 1.0}


def parse_register_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise HTTPException(422, "Enter an attendance date in YYYY-MM-DD format.") from None
    if parsed.isoformat() != value:
        raise HTTPException(422, "Enter an attendance date in YYYY-MM-DD format.")
    return parsed


async def lock_register(session: AsyncSession, school_id: str, section_id: str, day: date) -> None:
    # A row lock alone cannot serialize the first save before a register exists.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:register, 0))"),
        {"register": f"daily-attendance:{school_id}:{section_id}:{day.isoformat()}"},
    )


async def get_register(
    session: AsyncSession, school_id: str, section_id: str, year_id: str, day: date,
) -> AttendanceSession | None:
    return await session.scalar(select(AttendanceSession).where(
        AttendanceSession.school_id == school_id,
        AttendanceSession.section_id == section_id,
        AttendanceSession.academic_year_id == year_id,
        AttendanceSession.attendance_date == day.isoformat(),
        AttendanceSession.session_mode == "DAILY",
    ).order_by(AttendanceSession.created_at, AttendanceSession.id).limit(1))


async def get_roster(
    session: AsyncSession, school_id: str, section_id: str, year_id: str,
) -> set[str]:
    return set((await session.scalars(select(StudentEnrollment.student_id).where(
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.section_id == section_id,
        StudentEnrollment.academic_year_id == year_id,
        StudentEnrollment.status.in_(["ACTIVE", "ENROLLED"]),
    ))).all())


async def get_register_records(
    session: AsyncSession, register: AttendanceSession, day: date, roster: set[str],
) -> dict[str, StudentAttendanceRecord]:
    record = StudentAttendanceRecord
    rows = (await session.scalars(select(record).where(
        record.school_id == register.school_id,
        record.section_id == register.section_id,
        or_(record.attendance_date == register.attendance_date, record.date == day),
        record.student_id.in_(roster),
        or_(
            record.academic_year_id == register.academic_year_id,
            record.academic_year_id.is_(None) & or_(
                record.session_id.in_([register.id, register.academic_year_id]),
                record.session_id.is_(None),
            ),
        ),
    ))).all()
    by_student = {row.student_id: row for row in rows}
    if len(by_student) != len(rows):
        raise HTTPException(409, "Duplicate daily records must be resolved before changing this register.")
    return by_student
