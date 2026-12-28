import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import distinct, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.v1.principal.deps import require_principal
from app.core.client_ip import get_client_ip
from app.db.base import generate_id
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id
from app.models.academic import AcademicYear, Class, Section
from app.models.audit import AuditLog
from app.models.principal import (
    BellScheduleSlot,
    BellScheduleTemplate,
    ClassBellSchedule,
    PeriodSlotType,
    SubjectTeacherAssignment,
    TimetableSlot,
    generate_bss_id,
    generate_bst_id,
    generate_tts_id,
)
from app.models.teacher_lifecycle import TeacherEmployment
from app.models.user import User

router = APIRouter(prefix="/timetable", tags=["Principal Timetable"])


async def _resolve_active_session_id(session: AsyncSession, school_id: str) -> str:
    ay_stmt = (
        select(AcademicYear)
        .where(
            AcademicYear.school_id == school_id,
            or_(AcademicYear.is_active == True, AcademicYear.status == "ACTIVE"),
        )
        .order_by(AcademicYear.created_at.desc())
        .limit(1)
    )
    ay_res = await session.execute(ay_stmt)
    active_ay = ay_res.scalar_one_or_none()
    return active_ay.id if active_ay else "ay-2026-2027"


async def _resolve_section_bell_schedule(
    session: AsyncSession, school_id: str, session_id: str, class_id: str
):
    # 1. Check Class mapping
    mapping_stmt = (
        select(ClassBellSchedule)
        .where(
            ClassBellSchedule.school_id == school_id,
            ClassBellSchedule.session_id == session_id,
            ClassBellSchedule.class_id == class_id,
        )
    )
    mapping = (await session.execute(mapping_stmt)).scalar_one_or_none()
    template_id = mapping.template_id if mapping else None

    template = None
    if template_id:
        t_stmt = (
            select(BellScheduleTemplate)
            .options(selectinload(BellScheduleTemplate.slots))
            .where(
                BellScheduleTemplate.id == template_id,
                BellScheduleTemplate.school_id == school_id,
            )
        )
        template = (await session.execute(t_stmt)).scalar_one_or_none()

    if not template:
        # Fallback to any active template in the session
        fb_stmt = (
            select(BellScheduleTemplate)
            .options(selectinload(BellScheduleTemplate.slots))
            .where(
                BellScheduleTemplate.school_id == school_id,
                BellScheduleTemplate.session_id == session_id,
                BellScheduleTemplate.is_active == True,
            )
            .order_by(BellScheduleTemplate.name.asc())
            .limit(1)
        )
        template = (await session.execute(fb_stmt)).scalar_one_or_none()

    if not template:
        # Auto-create default Standard Academic Schedule if totally empty
        template = BellScheduleTemplate(
            id=generate_bst_id(),
            school_id=school_id,
            session_id=session_id,
            name="General School Schedule",
            description="Default standard bell schedule",
            is_active=True,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        session.add(template)
        await session.flush()

        default_slots_def = [
            ("Assembly", PeriodSlotType.ASSEMBLY, "08:00", "08:30"),
            ("Period 1", PeriodSlotType.ACADEMIC, "08:30", "09:15"),
            ("Period 2", PeriodSlotType.ACADEMIC, "09:15", "10:00"),
            ("Break", PeriodSlotType.BREAK, "10:00", "10:15"),
            ("Period 3", PeriodSlotType.ACADEMIC, "10:15", "11:00"),
            ("Period 4", PeriodSlotType.ACADEMIC, "11:00", "11:45"),
            ("Lunch", PeriodSlotType.BREAK, "11:45", "12:30"),
            ("Period 5", PeriodSlotType.ACADEMIC, "12:30", "13:15"),
            ("Period 6", PeriodSlotType.ACADEMIC, "13:15", "14:00"),
            ("Period 7", PeriodSlotType.ACADEMIC, "14:00", "14:45"),
            ("Period 8", PeriodSlotType.ACADEMIC, "14:45", "15:30"),
        ]
        created_slots = []
        for idx, (s_name, s_type, s_start, s_end) in enumerate(default_slots_def, start=1):
            sl = BellScheduleSlot(
                id=generate_bss_id(),
                school_id=school_id,
                template_id=template.id,
                name=s_name,
                slot_type=s_type,
                start_time=s_start,
                end_time=s_end,
                order_index=idx,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
            session.add(sl)
            created_slots.append(sl)
        await session.commit()
        # Touching template.slots here would lazy-load it, which an async session cannot do.
        return template, created_slots

    sorted_slots = sorted(template.slots, key=lambda s: s.order_index) if template.slots else []
    return template, sorted_slots


class TimetableSlotPayload(BaseModel):
    day_of_week: int = Field(..., ge=1, le=6, description="1=Mon, 2=Tue, 3=Wed, 4=Thu, 5=Fri, 6=Sat")
    period_number: int = Field(..., ge=1, description="Period number (1-based index)")
    offering_id: Optional[str] = None
    teacher_id: Optional[str] = None
    room: Optional[str] = None
    slot_id: Optional[str] = None


@router.get("/section/{section_id}")
async def get_section_timetable(
    section_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Resolve section
    sec_stmt = (
        select(Section, Class)
        .join(Class, Section.class_id == Class.id)
        .where(Section.id == section_id, Section.school_id == school_id)
    )
    sec_row = (await session.execute(sec_stmt)).first()
    if not sec_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Section {section_id} not found.",
        )
    section_obj, class_obj = sec_row

    # 2. Fetch subject names lookup
    subj_rows = (await session.execute(text("SELECT id, name, code FROM subjects"))).fetchall()
    subj_name_map = {sr.id: sr.name for sr in subj_rows}

    # 3. Query all slots for this section in active session
    slot_stmt = (
        select(
            TimetableSlot.id,
            TimetableSlot.day_of_week,
            TimetableSlot.period_number,
            TimetableSlot.offering_id,
            TimetableSlot.teacher_id,
            TimetableSlot.room,
            User.name.label("teacher_name"),
        )
        .join(User, TimetableSlot.teacher_id == User.id)
        .where(
            TimetableSlot.school_id == school_id,
            TimetableSlot.session_id == session_id,
            TimetableSlot.section_id == section_id,
        )
        .order_by(TimetableSlot.day_of_week.asc(), TimetableSlot.period_number.asc())
    )
    slot_rows = (await session.execute(slot_stmt)).fetchall()

    slots_data = [
        {
            "id": r.id,
            "day_of_week": r.day_of_week,
            "period_number": r.period_number,
            "offering_id": r.offering_id,
            "subject_name": subj_name_map.get(r.offering_id)
            or r.offering_id.replace("sub-c9-", "").replace("sub-", "").title(),
            "teacher_id": r.teacher_id,
            "teacher_name": r.teacher_name,
            "room": r.room or "Standard Classroom",
        }
        for r in slot_rows
    ]

    # 4. Resolve Bell Schedule for this Class & Section
    template, bell_slots = await _resolve_section_bell_schedule(session, school_id, session_id, class_obj.id)
    periods = [
        {
            "period_number": s.order_index,
            "slot_id": s.id,
            "name": s.name,
            "slot_type": s.slot_type.value if hasattr(s.slot_type, "value") else str(s.slot_type),
            "start_time": s.start_time,
            "end_time": s.end_time,
            "time_range": f"{s.start_time} - {s.end_time}",
        }
        for s in bell_slots
    ]

    return {
        "status": "ok",
        "academic_session_id": session_id,
        "section": {
            "section_id": section_obj.id,
            "section_name": section_obj.name,
            "class_id": class_obj.id,
            "class_name": class_obj.name,
        },
        "bell_schedule": {
            "template_id": template.id if template else None,
            "template_name": template.name if template else "General Schedule",
            "slot_count": len(periods),
        },
        "periods": periods,
        "total_slots": len(slots_data),
        "slots": slots_data,
    }


@router.get("/teacher/{teacher_id}")
async def get_teacher_timetable(
    teacher_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    session_id = await _resolve_active_session_id(session, school_id)

    # Resolve target_teacher_id if passed employee id
    target_user_id = teacher_id
    if teacher_id.startswith(("emp-", "te-")):
        emp_row = (
            await session.execute(
                select(TeacherEmployment).where(
                    TeacherEmployment.id == teacher_id,
                    TeacherEmployment.school_id == school_id,
                )
            )
        ).scalar_one_or_none()
        if emp_row:
            target_user_id = emp_row.user_id

    teacher_user = await session.get(User, target_user_id)
    emp_in_school = (
        await session.execute(
            select(TeacherEmployment.id).where(
                TeacherEmployment.user_id == target_user_id,
                TeacherEmployment.school_id == school_id,
            ).limit(1)
        )
    ).scalar_one_or_none()
    if not teacher_user or (teacher_user.school_id != school_id and not emp_in_school):
        raise HTTPException(status_code=404, detail=f"Teacher {teacher_id} not found.")

    subj_rows = (await session.execute(text("SELECT id, name, code FROM subjects"))).fetchall()
    subj_name_map = {sr.id: sr.name for sr in subj_rows}

    # Query teacher's weekly periods across all sections
    slot_stmt = (
        select(
            TimetableSlot.id,
            TimetableSlot.day_of_week,
            TimetableSlot.period_number,
            TimetableSlot.offering_id,
            TimetableSlot.room,
            Section.id.label("section_id"),
            Section.name.label("section_name"),
            Class.id.label("class_id"),
            Class.name.label("class_name"),
        )
        .join(Section, TimetableSlot.section_id == Section.id)
        .join(Class, Section.class_id == Class.id)
        .where(
            TimetableSlot.school_id == school_id,
            TimetableSlot.session_id == session_id,
            TimetableSlot.teacher_id == target_user_id,
        )
        .order_by(TimetableSlot.day_of_week.asc(), TimetableSlot.period_number.asc())
    )
    rows = (await session.execute(slot_stmt)).fetchall()

    slots_data = [
        {
            "id": r.id,
            "day_of_week": r.day_of_week,
            "period_number": r.period_number,
            "offering_id": r.offering_id,
            "subject_name": subj_name_map.get(r.offering_id)
            or r.offering_id.replace("sub-c9-", "").replace("sub-", "").title(),
            "class_id": r.class_id,
            "class_name": r.class_name,
            "section_id": r.section_id,
            "section_name": r.section_name,
            "room": r.room or "Standard Classroom",
        }
        for r in rows
    ]

    return {
        "status": "ok",
        "academic_session_id": session_id,
        "teacher": {
            "teacher_id": teacher_user.id,
            "name": teacher_user.name,
            "email": teacher_user.email,
        },
        "weekly_periods_count": len(slots_data),
        "slots": slots_data,
    }


@router.get("/available-teachers")
async def get_available_teachers(
    day_of_week: int = Query(..., ge=1, le=6),
    period_number: int = Query(..., ge=1, le=8),
    section_id: Optional[str] = Query(None),
    request: Request = None,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Fetch all active teachers
    stmt = (
        select(
            User.id.label("user_id"),
            User.name.label("name"),
            User.email.label("email"),
            TeacherEmployment.employee_code,
            TeacherEmployment.department,
        )
        .join(TeacherEmployment, TeacherEmployment.user_id == User.id)
        .where(
            TeacherEmployment.school_id == school_id,
            TeacherEmployment.employment_status == "ACTIVE",
        )
        .order_by(User.name.asc())
    )
    teachers = (await session.execute(stmt)).fetchall()

    # 2. Query busy slots at (day_of_week, period_number)
    busy_stmt = (
        select(
            TimetableSlot.teacher_id,
            TimetableSlot.section_id,
            Section.name.label("section_name"),
            Class.name.label("class_name"),
        )
        .join(Section, TimetableSlot.section_id == Section.id)
        .join(Class, Section.class_id == Class.id)
        .where(
            TimetableSlot.school_id == school_id,
            TimetableSlot.session_id == session_id,
            TimetableSlot.day_of_week == day_of_week,
            TimetableSlot.period_number == period_number,
        )
    )
    busy_rows = (await session.execute(busy_stmt)).fetchall()
    busy_map = {
        r.teacher_id: {
            "section_id": r.section_id,
            "busy_in_section": f"{r.class_name} - {r.section_name}",
        }
        for r in busy_rows
    }

    result = []
    for t in teachers:
        b_info = busy_map.get(t.user_id)
        is_free = b_info is None or (section_id and b_info["section_id"] == section_id)
        result.append({
            "teacher_id": t.user_id,
            "name": t.name,
            "email": t.email,
            "employee_code": t.employee_code,
            "department": t.department,
            "is_available": is_free,
            "busy_in_section": b_info["busy_in_section"] if b_info and not is_free else None,
        })

    return {
        "status": "ok",
        "day_of_week": day_of_week,
        "period_number": period_number,
        "teachers": result,
    }


@router.put("/section/{section_id}/slot")
async def update_timetable_slot(
    section_id: str,
    payload: TimetableSlotPayload,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    actor_id = principal_ctx.get("user_id")
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Validate section
    sec_stmt = (
        select(Section, Class)
        .join(Class, Section.class_id == Class.id)
        .where(Section.id == section_id, Section.school_id == school_id)
    )
    sec_row = (await session.execute(sec_stmt)).first()
    if not sec_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Section {section_id} not found.",
        )
    section_obj, class_obj = sec_row

    # 2. Check existing slot in this section
    existing_slot_stmt = select(TimetableSlot).where(
        TimetableSlot.school_id == school_id,
        TimetableSlot.session_id == session_id,
        TimetableSlot.section_id == section_id,
        TimetableSlot.day_of_week == payload.day_of_week,
        TimetableSlot.period_number == payload.period_number,
    )
    existing_slot = (await session.execute(existing_slot_stmt)).scalar_one_or_none()

    # 3. Handle clearing slot
    if not payload.offering_id or not payload.teacher_id:
        if existing_slot:
            await session.delete(existing_slot)

            audit_entry = AuditLog(
                id=generate_id("aud"),
                actor_user_id=actor_id if actor_id and (await session.get(User, actor_id)) else None,
                action="PRINCIPAL_CLEARED_TIMETABLE_SLOT",
                target_type="section",
                target_id=section_id,
                details=json.dumps({
                    "school_id": school_id,
                    "section_id": section_id,
                    "class_name": class_obj.name,
                    "section_name": section_obj.name,
                    "day_of_week": payload.day_of_week,
                    "period_number": payload.period_number,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }),
                ip_address=get_client_ip(request),
                request_id=getattr(request.state, "request_id", None),
            )
            session.add(audit_entry)
            await session.commit()

        return {
            "status": "ok",
            "message": f"Cleared Day {payload.day_of_week} Period {payload.period_number} for {class_obj.name} - {section_obj.name}.",
            "section_id": section_id,
            "slot": None,
        }

    # 4. Resolve teacher user_id
    raw_teacher_id = payload.teacher_id.strip()
    target_user_id = raw_teacher_id
    if raw_teacher_id.startswith(("emp-", "te-")):
        emp_row = (
            await session.execute(
                select(TeacherEmployment).where(
                    TeacherEmployment.id == raw_teacher_id,
                    TeacherEmployment.school_id == school_id,
                )
            )
        ).scalar_one_or_none()
        if emp_row:
            target_user_id = emp_row.user_id

    teacher_user = await session.get(User, target_user_id)
    emp_in_school = (
        await session.execute(
            select(TeacherEmployment.id).where(
                TeacherEmployment.user_id == target_user_id,
                TeacherEmployment.school_id == school_id,
            ).limit(1)
        )
    ).scalar_one_or_none()
    if not teacher_user or (teacher_user.school_id != school_id and not emp_in_school):
        raise HTTPException(status_code=404, detail="Teacher user not found.")

    # 5. CONFLICT GUARD: Check if teacher is already assigned to ANOTHER section in this exact slot
    conflict_stmt = (
        select(TimetableSlot, Section, Class)
        .join(Section, TimetableSlot.section_id == Section.id)
        .join(Class, Section.class_id == Class.id)
        .where(
            TimetableSlot.school_id == school_id,
            TimetableSlot.session_id == session_id,
            TimetableSlot.day_of_week == payload.day_of_week,
            TimetableSlot.period_number == payload.period_number,
            TimetableSlot.teacher_id == target_user_id,
            TimetableSlot.section_id != section_id,
        )
    )
    conflict_row = (await session.execute(conflict_stmt)).first()
    if conflict_row:
        c_slot, c_sec, c_cls = conflict_row
        day_names = {1: "Monday", 2: "Tuesday", 3: "Wednesday", 4: "Thursday", 5: "Friday", 6: "Saturday"}
        day_str = day_names.get(payload.day_of_week, f"Day {payload.day_of_week}")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Teacher {teacher_user.name} is already assigned to {c_cls.name} - {c_sec.name} during {day_str} Period {payload.period_number}.",
        )

    # 6. Upsert Slot
    if existing_slot:
        existing_slot.offering_id = payload.offering_id
        existing_slot.teacher_id = target_user_id
        existing_slot.room = payload.room
        if payload.slot_id:
            existing_slot.slot_id = payload.slot_id
        existing_slot.updated_at = datetime.now(timezone.utc)
    else:
        new_slot = TimetableSlot(
            id=generate_tts_id(),
            school_id=school_id,
            session_id=session_id,
            section_id=section_id,
            offering_id=payload.offering_id,
            teacher_id=target_user_id,
            day_of_week=payload.day_of_week,
            period_number=payload.period_number,
            room=payload.room,
            slot_id=payload.slot_id,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        session.add(new_slot)

    # 7. Audit Log
    audit_entry = AuditLog(
        id=generate_id("aud"),
        actor_user_id=actor_id if actor_id and (await session.get(User, actor_id)) else None,
        action="PRINCIPAL_SCHEDULED_TIMETABLE_SLOT",
        target_type="section",
        target_id=section_id,
        details=json.dumps({
            "school_id": school_id,
            "section_id": section_id,
            "class_name": class_obj.name,
            "section_name": section_obj.name,
            "day_of_week": payload.day_of_week,
            "period_number": payload.period_number,
            "offering_id": payload.offering_id,
            "teacher_id": target_user_id,
            "teacher_name": teacher_user.name,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }),
        ip_address=get_client_ip(request),
        request_id=getattr(request.state, "request_id", None),
    )
    session.add(audit_entry)
    await session.commit()

    return {
        "status": "ok",
        "message": f"Successfully scheduled {class_obj.name} - {section_obj.name} Day {payload.day_of_week} Period {payload.period_number}.",
        "slot": {
            "section_id": section_id,
            "day_of_week": payload.day_of_week,
            "period_number": payload.period_number,
            "offering_id": payload.offering_id,
            "teacher_id": target_user_id,
            "teacher_name": teacher_user.name,
            "room": payload.room,
        },
    }
