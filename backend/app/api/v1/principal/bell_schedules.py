import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import delete, distinct, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.v1.principal.deps import require_principal
from app.core.client_ip import get_client_ip
from app.db.base import generate_id
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id
from app.models.academic import AcademicYear, Class
from app.models.audit import AuditLog
from app.models.principal import (
    BellScheduleSlot,
    BellScheduleTemplate,
    ClassBellSchedule,
    PeriodSlotType,
    generate_bss_id,
    generate_bst_id,
    generate_cbs_id,
)
from app.schemas.bell_schedule import (
    BellScheduleSlotCreate,
    BellScheduleTemplateCreate,
    BellScheduleTemplateUpdate,
    ClassAllocationBulkUpdate,
    time_to_minutes,
)

router = APIRouter(prefix="/bell-schedules", tags=["Principal Bell Schedules"])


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


def _validate_slots_no_overlap(slots: List[BellScheduleSlotCreate]) -> None:
    """Ensure no period overlap and no duplicate names within the same schedule template."""
    names_seen = set()
    parsed_intervals = []

    for idx, s in enumerate(slots):
        name_clean = s.name.strip().lower()
        if name_clean in names_seen:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Duplicate period name '{s.name}' in schedule template. Period names must be unique.",
            )
        names_seen.add(name_clean)

        s_min = time_to_minutes(s.start_time)
        e_min = time_to_minutes(s.end_time)
        if e_min <= s_min:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Period '{s.name}' has invalid timing: end_time ({s.end_time}) must be after start_time ({s.start_time}).",
            )
        parsed_intervals.append((s_min, e_min, s.name, s.start_time, s.end_time))

    # Check pairwise overlap
    n = len(parsed_intervals)
    for i in range(n):
        s1, e1, name1, start1, end1 = parsed_intervals[i]
        for j in range(i + 1, n):
            s2, e2, name2, start2, end2 = parsed_intervals[j]
            # Overlap condition: max(start) < min(end)
            if max(s1, s2) < min(e1, e2):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Period collision detected between '{name1}' ({start1}-{end1}) "
                        f"and '{name2}' ({start2}-{end2}). Time slots within a Bell Schedule cannot overlap."
                    ),
                )


@router.get("")
async def list_bell_schedules(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    session_id = await _resolve_active_session_id(session, school_id)

    # Fetch templates with slots
    stmt = (
        select(BellScheduleTemplate)
        .options(
            selectinload(BellScheduleTemplate.slots),
            selectinload(BellScheduleTemplate.class_mappings),
        )
        .where(
            BellScheduleTemplate.school_id == school_id,
            BellScheduleTemplate.session_id == session_id,
        )
        .order_by(BellScheduleTemplate.name.asc())
    )
    res = await session.execute(stmt)
    templates = res.scalars().all()

    # Also resolve class names for mapped classes
    cls_stmt = select(Class.id, Class.name).where(Class.school_id == school_id)
    cls_res = await session.execute(cls_stmt)
    class_name_map = {row.id: row.name for row in cls_res.fetchall()}

    results = []
    for t in templates:
        sorted_slots = sorted(t.slots, key=lambda s: s.order_index)
        mapped = [
            {"class_id": m.class_id, "class_name": class_name_map.get(m.class_id, m.class_id)}
            for m in t.class_mappings
        ]
        results.append({
            "id": t.id,
            "name": t.name,
            "description": t.description,
            "is_active": t.is_active,
            "slot_count": len(t.slots),
            "slots": [
                {
                    "id": s.id,
                    "name": s.name,
                    "slot_type": s.slot_type.value if hasattr(s.slot_type, "value") else str(s.slot_type),
                    "start_time": s.start_time,
                    "end_time": s.end_time,
                    "order_index": s.order_index,
                }
                for s in sorted_slots
            ],
            "mapped_class_count": len(mapped),
            "mapped_classes": mapped,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "updated_at": t.updated_at.isoformat() if t.updated_at else None,
        })

    return {
        "status": "ok",
        "school_id": school_id,
        "session_id": session_id,
        "templates": results,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_bell_schedule(
    payload: BellScheduleTemplateCreate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    actor_id = principal_ctx.get("user_id") or "principal"
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Enforce temporal non-overlap validation
    _validate_slots_no_overlap(payload.slots)

    # 2. Check duplicate template name for this session
    dup_stmt = select(BellScheduleTemplate.id).where(
        BellScheduleTemplate.school_id == school_id,
        BellScheduleTemplate.session_id == session_id,
        func.lower(BellScheduleTemplate.name) == payload.name.strip().lower(),
    )
    dup = (await session.execute(dup_stmt)).scalar_one_or_none()
    if dup:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A Bell Schedule template named '{payload.name}' already exists for this academic session.",
        )

    # 3. Create Template
    template = BellScheduleTemplate(
        id=generate_bst_id(),
        school_id=school_id,
        session_id=session_id,
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        is_active=payload.is_active,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    session.add(template)
    await session.flush()

    # 4. Sort and create slots
    # Sort slots chronologically by start_time
    sorted_inputs = sorted(payload.slots, key=lambda s: time_to_minutes(s.start_time))
    created_slots = []
    for idx, s in enumerate(sorted_inputs, start=1):
        slot = BellScheduleSlot(
            id=generate_bss_id(),
            school_id=school_id,
            template_id=template.id,
            name=s.name.strip(),
            slot_type=PeriodSlotType(s.slot_type.value),
            start_time=s.start_time,
            end_time=s.end_time,
            order_index=idx,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        session.add(slot)
        created_slots.append(slot)

    # 5. Audit Log
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=actor_id,
        action="PRINCIPAL_CREATED_BELL_SCHEDULE",
        target_type="bell_schedule_template",
        target_id=template.id,
        details=json.dumps({
            "school_id": school_id,
            "session_id": session_id,
            "template_name": template.name,
            "slot_count": len(created_slots),
            "slots": [{"name": s.name, "start": s.start_time, "end": s.end_time} for s in created_slots],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }),
        ip_address=get_client_ip(request),
    )
    session.add(audit)
    await session.commit()

    return {
        "status": "ok",
        "message": f"Bell Schedule '{template.name}' created with {len(created_slots)} time slots.",
        "template": {
            "id": template.id,
            "name": template.name,
            "description": template.description,
            "is_active": template.is_active,
            "slot_count": len(created_slots),
            "slots": [
                {
                    "id": s.id,
                    "name": s.name,
                    "slot_type": s.slot_type.value,
                    "start_time": s.start_time,
                    "end_time": s.end_time,
                    "order_index": s.order_index,
                }
                for s in created_slots
            ],
            "mapped_class_count": 0,
            "mapped_classes": [],
        },
    }


@router.get("/{template_id}")
async def get_bell_schedule_detail(
    template_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"

    stmt = (
        select(BellScheduleTemplate)
        .options(
            selectinload(BellScheduleTemplate.slots),
            selectinload(BellScheduleTemplate.class_mappings),
        )
        .where(
            BellScheduleTemplate.id == template_id,
            BellScheduleTemplate.school_id == school_id,
        )
    )
    res = await session.execute(stmt)
    template = res.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail=f"Bell Schedule '{template_id}' not found.")

    cls_stmt = select(Class.id, Class.name).where(Class.school_id == school_id)
    cls_res = await session.execute(cls_stmt)
    class_name_map = {row.id: row.name for row in cls_res.fetchall()}

    sorted_slots = sorted(template.slots, key=lambda s: s.order_index)
    mapped = [
        {"class_id": m.class_id, "class_name": class_name_map.get(m.class_id, m.class_id)}
        for m in template.class_mappings
    ]

    return {
        "status": "ok",
        "template": {
            "id": template.id,
            "name": template.name,
            "description": template.description,
            "is_active": template.is_active,
            "slot_count": len(template.slots),
            "slots": [
                {
                    "id": s.id,
                    "name": s.name,
                    "slot_type": s.slot_type.value if hasattr(s.slot_type, "value") else str(s.slot_type),
                    "start_time": s.start_time,
                    "end_time": s.end_time,
                    "order_index": s.order_index,
                }
                for s in sorted_slots
            ],
            "mapped_class_count": len(mapped),
            "mapped_classes": mapped,
        },
    }


@router.put("/{template_id}")
async def update_bell_schedule(
    template_id: str,
    payload: BellScheduleTemplateUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    actor_id = principal_ctx.get("user_id") or "principal"

    stmt = (
        select(BellScheduleTemplate)
        .options(selectinload(BellScheduleTemplate.slots))
        .where(
            BellScheduleTemplate.id == template_id,
            BellScheduleTemplate.school_id == school_id,
        )
    )
    template = (await session.execute(stmt)).scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail=f"Bell Schedule '{template_id}' not found.")

    if payload.name is not None and payload.name.strip():
        # Check duplicate name
        dup_stmt = select(BellScheduleTemplate.id).where(
            BellScheduleTemplate.school_id == school_id,
            BellScheduleTemplate.session_id == template.session_id,
            BellScheduleTemplate.id != template_id,
            func.lower(BellScheduleTemplate.name) == payload.name.strip().lower(),
        )
        dup = (await session.execute(dup_stmt)).scalar_one_or_none()
        if dup:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Another Bell Schedule named '{payload.name}' already exists in this session.",
            )
        template.name = payload.name.strip()

    if payload.description is not None:
        template.description = payload.description.strip() if payload.description else None

    if payload.is_active is not None:
        template.is_active = payload.is_active

    template.updated_at = datetime.now(timezone.utc)

    # If slots provided, validate and replace
    if payload.slots is not None:
        if len(payload.slots) == 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A Bell Schedule must have at least one period time slot.",
            )
        _validate_slots_no_overlap(payload.slots)

        # Remove existing slots
        await session.execute(
            delete(BellScheduleSlot).where(BellScheduleSlot.template_id == template_id)
        )

        sorted_inputs = sorted(payload.slots, key=lambda s: time_to_minutes(s.start_time))
        for idx, s in enumerate(sorted_inputs, start=1):
            slot = BellScheduleSlot(
                id=generate_bss_id(),
                school_id=school_id,
                template_id=template.id,
                name=s.name.strip(),
                slot_type=PeriodSlotType(s.slot_type.value),
                start_time=s.start_time,
                end_time=s.end_time,
                order_index=idx,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
            session.add(slot)

    # Audit
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=actor_id,
        action="PRINCIPAL_UPDATED_BELL_SCHEDULE",
        target_type="bell_schedule_template",
        target_id=template.id,
        details=json.dumps({
            "school_id": school_id,
            "template_name": template.name,
            "updated_slots": len(payload.slots) if payload.slots is not None else None,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }),
        ip_address=get_client_ip(request),
    )
    session.add(audit)
    await session.commit()

    return {"status": "ok", "message": f"Bell Schedule '{template.name}' updated successfully."}


@router.delete("/{template_id}")
async def delete_bell_schedule(
    template_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    actor_id = principal_ctx.get("user_id") or "principal"

    template = (await session.execute(
        select(BellScheduleTemplate).where(
            BellScheduleTemplate.id == template_id,
            BellScheduleTemplate.school_id == school_id,
        )
    )).scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail=f"Bell Schedule '{template_id}' not found.")

    # Check if classes are mapped
    mapped_count = (await session.execute(
        select(func.count(ClassBellSchedule.id)).where(ClassBellSchedule.template_id == template_id)
    )).scalar() or 0

    if mapped_count > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot delete schedule '{template.name}' because {mapped_count} classes are currently using it. Reassign those classes to another schedule first.",
        )

    await session.delete(template)

    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=actor_id,
        action="PRINCIPAL_DELETED_BELL_SCHEDULE",
        target_type="bell_schedule_template",
        target_id=template_id,
        details=json.dumps({
            "school_id": school_id,
            "template_name": template.name,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }),
        ip_address=get_client_ip(request),
    )
    session.add(audit)
    await session.commit()

    return {"status": "ok", "message": f"Bell Schedule '{template.name}' deleted successfully."}


# =========================================================================
# Class Allocations (Assign Bell Schedule Templates to Classes)
# =========================================================================

@router.get("/allocations/matrix")
async def get_class_schedule_allocations(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Fetch all permanent classes for school
    classes = (await session.execute(
        select(Class)
        .where(Class.school_id == school_id, Class.is_active == True)
        .order_by(Class.order_index.asc(), Class.name.asc())
    )).scalars().all()

    # 2. Fetch all mappings for session
    mappings = (await session.execute(
        select(ClassBellSchedule)
        .where(
            ClassBellSchedule.school_id == school_id,
            ClassBellSchedule.session_id == session_id,
        )
    )).scalars().all()
    mapping_by_class = {m.class_id: m.template_id for m in mappings}

    # 3. Fetch all active templates
    templates = (await session.execute(
        select(BellScheduleTemplate)
        .options(selectinload(BellScheduleTemplate.slots))
        .where(
            BellScheduleTemplate.school_id == school_id,
            BellScheduleTemplate.session_id == session_id,
            BellScheduleTemplate.is_active == True,
        )
        .order_by(BellScheduleTemplate.name.asc())
    )).scalars().all()

    template_dict = {
        t.id: {
            "id": t.id,
            "name": t.name,
            "slot_count": len(t.slots),
        }
        for t in templates
    }

    class_allocations = []
    for c in classes:
        t_id = mapping_by_class.get(c.id)
        t_info = template_dict.get(t_id) if t_id else None
        class_allocations.append({
            "class_id": c.id,
            "class_name": c.name,
            "assigned_template_id": t_id,
            "assigned_template_name": t_info["name"] if t_info else None,
            "slot_count": t_info["slot_count"] if t_info else 0,
        })

    return {
        "status": "ok",
        "session_id": session_id,
        "classes": class_allocations,
        "available_templates": list(template_dict.values()),
    }


@router.put("/allocations/matrix")
async def bulk_update_class_schedule_allocations(
    payload: ClassAllocationBulkUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    actor_id = principal_ctx.get("user_id") or "principal"
    session_id = await _resolve_active_session_id(session, school_id)

    # Validate that templates exist
    t_ids = {a.template_id for a in payload.allocations if a.template_id}
    if t_ids:
        existing_t = (await session.execute(
            select(BellScheduleTemplate.id).where(
                BellScheduleTemplate.school_id == school_id,
                BellScheduleTemplate.id.in_(list(t_ids)),
            )
        )).scalars().all()
        missing = t_ids - set(existing_t)
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid Bell Schedule Template IDs: {list(missing)} not found.",
            )

    # Validate that classes exist and belong to current school
    c_ids = {a.class_id for a in payload.allocations if a.class_id}
    if c_ids:
        existing_c = (await session.execute(
            select(Class.id).where(
                Class.school_id == school_id,
                Class.id.in_(list(c_ids)),
            )
        )).scalars().all()
        missing_c = c_ids - set(existing_c)
        if missing_c:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid Class IDs: {list(missing_c)} not found in current school.",
            )

    updated_count = 0
    for a in payload.allocations:
        # Check existing
        existing_mapping = (await session.execute(
            select(ClassBellSchedule).where(
                ClassBellSchedule.school_id == school_id,
                ClassBellSchedule.session_id == session_id,
                ClassBellSchedule.class_id == a.class_id,
            )
        )).scalar_one_or_none()

        if a.template_id:
            if existing_mapping:
                existing_mapping.template_id = a.template_id
                existing_mapping.updated_at = datetime.now(timezone.utc)
            else:
                new_map = ClassBellSchedule(
                    id=generate_cbs_id(),
                    school_id=school_id,
                    session_id=session_id,
                    class_id=a.class_id,
                    template_id=a.template_id,
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
                session.add(new_map)
            updated_count += 1
        elif existing_mapping:
            # Unassign
            await session.delete(existing_mapping)
            updated_count += 1

    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=actor_id,
        action="PRINCIPAL_ALLOCATED_BELL_SCHEDULES",
        target_type="class_bell_schedules",
        target_id=f"school-{school_id}",
        details=json.dumps({
            "school_id": school_id,
            "session_id": session_id,
            "allocations_count": len(payload.allocations),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }),
        ip_address=get_client_ip(request),
    )
    session.add(audit)
    await session.commit()

    return {
        "status": "ok",
        "message": f"Successfully updated bell schedule allocations for {updated_count} classes. All sections inherit automatically.",
        "allocated_count": updated_count,
    }
