from collections import Counter
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.teacher.deps import require_teacher
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, Section, Subject
from app.models.principal import TimetableSlot

router = APIRouter(prefix="/timetable", tags=["Teacher Timetable"])

DAY_NAMES = {
    1: "Monday",
    2: "Tuesday",
    3: "Wednesday",
    4: "Thursday",
    5: "Friday",
    6: "Saturday",
}


async def resolve_active_academic_year(session: AsyncSession, school_id: str) -> Optional[AcademicYear]:
    stmt = (
        select(AcademicYear)
        .where(
            AcademicYear.school_id == school_id,
            AcademicYear.status == "ACTIVE",
        )
        .order_by(AcademicYear.created_at.desc())
        .limit(1)
    )
    ay = (await session.execute(stmt)).scalar_one_or_none()
    if not ay:
        stmt_fb = (
            select(AcademicYear)
            .where(AcademicYear.school_id == school_id)
            .order_by(AcademicYear.created_at.desc())
            .limit(1)
        )
        ay = (await session.execute(stmt_fb)).scalar_one_or_none()
    return ay


@router.get("")
@router.get("/")
async def get_teacher_timetable(
    caller: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = caller["user_id"]
    school_id = caller.get("school_id") or "sch-main"

    ay = await resolve_active_academic_year(session, school_id)
    session_id = ay.id if ay else None
    session_name = ay.name if (ay and ay.name) else "2026-2027"

    subj_rows = (await session.execute(select(Subject.id, Subject.name, Subject.code))).fetchall()
    subj_map = {sr.id: (sr.name, sr.code) for sr in subj_rows}

    slot_stmt = (
        select(
            TimetableSlot.id.label("slot_id"),
            TimetableSlot.day_of_week,
            TimetableSlot.period_number,
            TimetableSlot.offering_id,
            TimetableSlot.room,
            TimetableSlot.start_time,
            TimetableSlot.end_time,
            Section.id.label("section_id"),
            Section.name.label("section_name"),
            Class.id.label("class_id"),
            Class.name.label("class_name"),
        )
        .join(Section, TimetableSlot.section_id == Section.id)
        .join(Class, Section.class_id == Class.id)
        .where(
            TimetableSlot.school_id == school_id,
            TimetableSlot.teacher_id == user_id,
        )
        .order_by(TimetableSlot.day_of_week.asc(), TimetableSlot.period_number.asc())
    )
    if session_id:
        slot_stmt = slot_stmt.where(TimetableSlot.session_id == session_id)

    rows = (await session.execute(slot_stmt)).fetchall()

    slots_data = []
    day_counts = Counter()

    for r in rows:
        s_info = subj_map.get(r.offering_id, (r.offering_id.replace("sub-", "").title(), "GEN"))
        day_counts[r.day_of_week] += 1
        slots_data.append({
            "slot_id": r.slot_id,
            "day_of_week": r.day_of_week,
            "day_name": DAY_NAMES.get(r.day_of_week, f"Day {r.day_of_week}"),
            "period_number": r.period_number,
            "section_id": r.section_id,
            "class_id": r.class_id,
            "class_name": r.class_name,
            "section_name": r.section_name,
            "subject_id": r.offering_id,
            "subject_name": s_info[0],
            "subject_code": s_info[1],
            "room": r.room or "Room 101",
            "start_time": r.start_time or f"Period {r.period_number}",
            "end_time": r.end_time or "",
        })

    weekly_periods_count = len(slots_data)
    total_weekly_hours = round(weekly_periods_count * 0.75, 1)  # 45 min per period
    free_periods_count = max(0, 48 - weekly_periods_count)

    busiest_day = "None"
    if day_counts:
        most_common_day_num, _ = day_counts.most_common(1)[0]
        busiest_day = DAY_NAMES.get(most_common_day_num, "Monday")

    payload = {
        "academic_session": session_name,
        "weekly_periods_count": weekly_periods_count,
        "total_weekly_hours": total_weekly_hours,
        "busiest_day": busiest_day,
        "free_periods_count": free_periods_count,
        "slots": slots_data,
        "total_slots": len(slots_data),
    }

    return {
        "status": "success",
        "data": payload,
        **payload,
    }
