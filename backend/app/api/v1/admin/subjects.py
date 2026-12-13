from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.client_ip import get_client_ip
from app.core.dependencies import require_principal
from app.db.session import get_db_session
from app.middleware.tenant import (
    get_current_school_id,
    get_current_user_id,
)
from app.models.academic import Class, ClassSubject, Section, Subject
from app.models.audit import AuditLog
from app.models.user import User

router = APIRouter(tags=["Admin Subjects & Class Mapping"])


async def require_admin_or_principal(
    ctx: Dict[str, Any] = Depends(require_principal),
) -> Dict[str, Any]:
    return ctx


def resolve_school_id(ctx: Dict[str, Any] = Depends(require_principal)) -> str:
    school_id = ctx.get("school_id") or get_current_school_id()
    if not school_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant context missing.",
        )
    return str(school_id)


def generate_subject_id() -> str:
    return f"sub-{uuid.uuid4().hex[:10]}"


def generate_cs_id() -> str:
    return f"cs-{uuid.uuid4().hex[:12]}"


def generate_audit_id() -> str:
    return f"aud-{uuid.uuid4().hex[:12]}"


# =========================================================================
# Schemas
# =========================================================================

class SubjectCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    code: str = Field(..., min_length=1, max_length=32)
    department: Optional[str] = "General"
    is_core: Optional[bool] = True
    is_active: Optional[bool] = True


class SubjectUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    department: Optional[str] = None
    is_core: Optional[bool] = None
    is_active: Optional[bool] = None


class ClassSubjectItem(BaseModel):
    subject_id: str
    is_core: Optional[bool] = True
    weekly_periods: Optional[int] = 4


class ClassSubjectBulkUpdate(BaseModel):
    subject_ids: Optional[List[str]] = None
    assignments: Optional[List[ClassSubjectItem]] = None


# =========================================================================
# 1. Global Subjects Master CRUD
# =========================================================================

@router.get("/subjects")
async def list_global_subjects(
    request: Request,
    search: Optional[str] = None,
    department: Optional[str] = None,
    is_active: Optional[bool] = None,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(resolve_school_id),
):
    query = select(Subject).where(
        (Subject.school_id == school_id) | (Subject.school_id.is_(None))
    )
    if is_active is not None:
        query = query.where(Subject.is_active == is_active)
    if department:
        query = query.where(Subject.department.ilike(f"%{department}%"))
    if search:
        search_filter = f"%{search.strip().lower()}%"
        query = query.where(
            Subject.name.ilike(search_filter) | Subject.code.ilike(search_filter)
        )

    query = query.order_by(Subject.name.asc())
    subjects = (await session.execute(query)).scalars().all()

    # Calculate mapped classes count for each subject scoped to this school
    sub_ids = [s.id for s in subjects]
    usage_map: Dict[str, int] = {}
    if sub_ids:
        usage_stmt = (
            select(ClassSubject.subject_id, text("count(class_id)"))
            .where(ClassSubject.subject_id.in_(sub_ids), ClassSubject.school_id == school_id)
            .group_by(ClassSubject.subject_id)
        )
        usage_rows = (await session.execute(usage_stmt)).fetchall()
        usage_map = {r[0]: r[1] for r in usage_rows}

    return {
        "status": "ok",
        "total": len(subjects),
        "subjects": [
            {
                "id": s.id,
                "name": s.name,
                "code": s.code,
                "department": s.department or "General",
                "is_core": s.is_core,
                "is_active": s.is_active,
                "mapped_classes_count": usage_map.get(s.id, 0),
                "created_at": s.created_at.isoformat() if s.created_at else None,
            }
            for s in subjects
        ],
    }


@router.post("/subjects", status_code=status.HTTP_201_CREATED)
async def create_global_subject(
    payload: SubjectCreate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(resolve_school_id),
):
    code_clean = payload.code.strip().upper()
    name_clean = payload.name.strip()

    # Check uniqueness of code
    exist_stmt = select(Subject).where(
        (Subject.school_id == school_id) | (Subject.school_id.is_(None)),
        Subject.code == code_clean,
    )
    if (await session.execute(exist_stmt)).scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Subject with code '{code_clean}' already exists.",
        )

    new_sub = Subject(
        id=generate_subject_id(),
        school_id=school_id,
        name=name_clean,
        slug=name_clean.lower().replace(" ", "-"),
        code=code_clean,
        department=payload.department.strip() if payload.department else "General",
        is_core=payload.is_core if payload.is_core is not None else True,
        is_active=payload.is_active if payload.is_active is not None else True,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    session.add(new_sub)
    await session.commit()

    return {
        "status": "ok",
        "message": f"Global Subject '{new_sub.name}' created successfully.",
        "subject": {
            "id": new_sub.id,
            "name": new_sub.name,
            "code": new_sub.code,
            "department": new_sub.department,
            "is_core": new_sub.is_core,
            "is_active": new_sub.is_active,
        },
    }


@router.get("/subjects/{subject_id}")
async def get_global_subject(
    subject_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(resolve_school_id),
):
    stmt = select(Subject).where(
        Subject.id == subject_id,
        (Subject.school_id == school_id) | (Subject.school_id.is_(None)),
    )
    sub = (await session.execute(stmt)).scalar_one_or_none()
    if not sub:
        raise HTTPException(status_code=404, detail="Subject not found.")

    # Get classes where this subject is mapped in this school
    cm_stmt = (
        select(Class)
        .join(ClassSubject, ClassSubject.class_id == Class.id)
        .where(
            ClassSubject.subject_id == subject_id,
            ClassSubject.school_id == school_id,
            Class.school_id == school_id,
        )
        .order_by(Class.order_index.asc())
    )
    mapped_classes = (await session.execute(cm_stmt)).scalars().all()

    return {
        "status": "ok",
        "subject": {
            "id": sub.id,
            "name": sub.name,
            "code": sub.code,
            "department": sub.department,
            "is_core": sub.is_core,
            "is_active": sub.is_active,
            "mapped_classes": [{"id": c.id, "name": c.name} for c in mapped_classes],
        },
    }


@router.put("/subjects/{subject_id}")
async def update_global_subject(
    subject_id: str,
    payload: SubjectUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(resolve_school_id),
):
    sub = await session.get(Subject, subject_id)
    if not sub or (sub.school_id != school_id and sub.school_id is not None):
        raise HTTPException(status_code=404, detail="Subject not found.")
    if sub.school_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Cannot modify platform-wide global subjects.",
        )

    if payload.name is not None:
        sub.name = payload.name.strip()
        sub.slug = sub.name.lower().replace(" ", "-")
    if payload.code is not None:
        sub.code = payload.code.strip().upper()
    if payload.department is not None:
        sub.department = payload.department.strip()
    if payload.is_core is not None:
        sub.is_core = payload.is_core
    if payload.is_active is not None:
        sub.is_active = payload.is_active

    sub.updated_at = datetime.now(timezone.utc)
    await session.commit()

    return {
        "status": "ok",
        "message": f"Subject '{sub.name}' updated successfully.",
        "subject": {
            "id": sub.id,
            "name": sub.name,
            "code": sub.code,
            "department": sub.department,
            "is_core": sub.is_core,
            "is_active": sub.is_active,
        },
    }


@router.delete("/subjects/{subject_id}")
async def delete_global_subject(
    subject_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(resolve_school_id),
):
    sub = await session.get(Subject, subject_id)
    if not sub or (sub.school_id != school_id and sub.school_id is not None):
        raise HTTPException(status_code=404, detail="Subject not found.")
    if sub.school_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Cannot delete platform-wide global subjects.",
        )

    # Remove class_subjects mappings scoped to this school
    await session.execute(
        text("DELETE FROM class_subjects WHERE subject_id = :sid AND school_id = :school_id"),
        {"sid": subject_id, "school_id": school_id},
    )
    # Remove timetable slots scoped to this school
    await session.execute(
        text("DELETE FROM timetable_slots WHERE offering_id = :sid AND school_id = :school_id"),
        {"sid": subject_id, "school_id": school_id},
    )
    # Remove subject teacher assignments scoped to this school
    await session.execute(
        text("DELETE FROM subject_teacher_assignments WHERE offering_id = :sid AND school_id = :school_id"),
        {"sid": subject_id, "school_id": school_id},
    )

    await session.delete(sub)
    await session.commit()

    return {
        "status": "ok",
        "message": f"Global Subject '{sub.name}' ({sub.code}) deleted successfully.",
    }


# =========================================================================
# 2. Class-Level Subject Mapping
# =========================================================================

@router.get("/classes/{class_id}/subjects")
async def get_class_subjects_mapping(
    class_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(resolve_school_id),
):
    # 1. Resolve Class scoped to school_id
    cls_stmt = select(Class).where(Class.id == class_id, Class.school_id == school_id)
    cls_obj = (await session.execute(cls_stmt)).scalar_one_or_none()
    if not cls_obj:
        raise HTTPException(status_code=404, detail=f"Class '{class_id}' not found.")

    # 2. Get currently mapped subjects
    cs_stmt = (
        select(ClassSubject, Subject)
        .join(Subject, ClassSubject.subject_id == Subject.id)
        .where(
            ClassSubject.class_id == class_id,
            ClassSubject.school_id == school_id,
        )
        .order_by(Subject.name.asc())
    )
    mapped_rows = (await session.execute(cs_stmt)).fetchall()

    mapped_subjects = [
        {
            "mapping_id": cs.id,
            "subject_id": s.id,
            "name": s.name,
            "code": s.code,
            "department": s.department,
            "is_core": cs.is_core,
            "weekly_periods": cs.weekly_periods,
            "is_active": s.is_active,
        }
        for cs, s in mapped_rows
    ]
    mapped_sub_ids = {m["subject_id"] for m in mapped_subjects}

    # 3. Get all available global subjects not yet mapped to this class
    all_global_stmt = (
        select(Subject)
        .where(
            (Subject.school_id == school_id) | (Subject.school_id.is_(None)),
            Subject.is_active == True,
        )
        .order_by(Subject.name.asc())
    )
    all_global = (await session.execute(all_global_stmt)).scalars().all()

    available_global = [
        {
            "subject_id": s.id,
            "name": s.name,
            "code": s.code,
            "department": s.department,
            "is_core": s.is_core,
        }
        for s in all_global
        if s.id not in mapped_sub_ids
    ]

    # 4. Get sections that inherit these subjects
    sec_stmt = (
        select(Section)
        .where(Section.class_id == class_id, Section.school_id == school_id)
        .order_by(Section.name.asc())
    )
    sections = (await session.execute(sec_stmt)).scalars().all()

    return {
        "status": "ok",
        "class_id": cls_obj.id,
        "class_name": cls_obj.name,
        "total_mapped_subjects": len(mapped_subjects),
        "mapped_subjects": mapped_subjects,
        "available_global_subjects": available_global,
        "inheriting_sections": [
            {"id": sec.id, "name": sec.name} for sec in sections
        ],
    }


@router.put("/classes/{class_id}/subjects")
async def bulk_update_class_subjects(
    class_id: str,
    payload: ClassSubjectBulkUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(resolve_school_id),
):
    cls_stmt = select(Class).where(Class.id == class_id, Class.school_id == school_id)
    cls_obj = (await session.execute(cls_stmt)).scalar_one_or_none()
    if not cls_obj:
        raise HTTPException(status_code=404, detail=f"Class '{class_id}' not found.")

    # Determine desired target subject list
    target_assignments: List[Dict[str, Any]] = []
    if payload.assignments is not None:
        for a in payload.assignments:
            target_assignments.append({
                "subject_id": a.subject_id,
                "is_core": a.is_core if a.is_core is not None else True,
                "weekly_periods": a.weekly_periods or 4,
            })
    elif payload.subject_ids is not None:
        for sid in payload.subject_ids:
            target_assignments.append({
                "subject_id": sid,
                "is_core": True,
                "weekly_periods": 4,
            })

    # Validate that all subjects exist and belong to this school or are global
    target_sids = [a["subject_id"] for a in target_assignments]
    if target_sids:
        existing_subs = (
            await session.execute(
                select(Subject.id).where(
                    Subject.id.in_(target_sids),
                    (Subject.school_id == school_id) | (Subject.school_id.is_(None)),
                )
            )
        ).scalars().all()
        missing = set(target_sids) - set(existing_subs)
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid subjects: {list(missing)} not found in Global Master.",
            )
            raise HTTPException(
                status_code=400,
                detail=f"Invalid subjects: {list(missing)} not found in Global Master.",
            )

    # Delete existing mappings for this class
    await session.execute(
        text("DELETE FROM class_subjects WHERE class_id = :class_id AND school_id = :school_id"),
        {"class_id": class_id, "school_id": school_id},
    )

    # Insert new mappings
    for a in target_assignments:
        cs = ClassSubject(
            id=generate_cs_id(),
            school_id=school_id,
            class_id=class_id,
            subject_id=a["subject_id"],
            is_core=a["is_core"],
            weekly_periods=a["weekly_periods"],
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        session.add(cs)

    # Audit log
    audit = AuditLog(
        id=generate_audit_id(),
        actor_user_id=get_current_user_id(),
        action="ADMIN_CONFIGURED_CLASS_SUBJECTS",
        target_type="class",
        target_id=class_id,
        details=json.dumps({
            "school_id": school_id,
            "class_id": class_id,
            "class_name": cls_obj.name,
            "mapped_subjects_count": len(target_assignments),
            "subject_ids": target_sids,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }),
        ip_address=get_client_ip(request),
        request_id=getattr(request.state, "request_id", None),
    )
    session.add(audit)
    await session.commit()

    return {
        "status": "ok",
        "message": f"Successfully mapped {len(target_assignments)} subjects to '{cls_obj.name}'. All sections inherit automatically.",
        "class_id": class_id,
        "class_name": cls_obj.name,
        "mapped_count": len(target_assignments),
    }


# =========================================================================
# 3. Section Read-Only Inherited View (Strict Section Inheritance)
# =========================================================================

@router.get("/sections/{section_id}/subjects")
async def get_section_inherited_subjects(
    section_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(resolve_school_id),
):
    # 1. Resolve section scoped to school_id
    sec_stmt = (
        select(Section, Class)
        .join(Class, Section.class_id == Class.id)
        .where(
            Section.id == section_id,
            Section.school_id == school_id,
            Class.school_id == school_id,
        )
    )
    sec_row = (await session.execute(sec_stmt)).first()
    if not sec_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Section '{section_id}' not found.",
        )
    section_obj, class_obj = sec_row

    # 2. STRICT INHERITANCE: Resolve subjects directly via parent Class
    cs_stmt = (
        select(
            Subject.id.label("subject_id"),
            Subject.name.label("subject_name"),
            Subject.code.label("subject_code"),
            Subject.department,
            ClassSubject.is_core,
            ClassSubject.weekly_periods,
        )
        .join(ClassSubject, Subject.id == ClassSubject.subject_id)
        .where(
            ClassSubject.class_id == class_obj.id,
            ClassSubject.school_id == school_id,
            Subject.is_active == True,
        )
        .order_by(ClassSubject.is_core.desc(), Subject.name.asc())
    )
    inherited_rows = (await session.execute(cs_stmt)).fetchall()

    inherited_subjects = [
        {
            "subject_id": r.subject_id,
            "name": r.subject_name,
            "code": r.subject_code,
            "department": r.department,
            "is_core": r.is_core,
            "weekly_periods": r.weekly_periods,
            "inherited": True,
        }
        for r in inherited_rows
    ]

    return {
        "status": "ok",
        "section_id": section_obj.id,
        "section_name": section_obj.name,
        "class_id": class_obj.id,
        "class_name": class_obj.name,
        "is_read_only": True,
        "inheritance_source": "CLASS",
        "inheritance_note": f"Section {section_obj.name} strictly inherits all {len(inherited_subjects)} subjects from parent {class_obj.name}.",
        "inherited_subjects": inherited_subjects,
    }


# Prohibit direct subject mutation at the section level!
@router.post("/sections/{section_id}/subjects")
@router.put("/sections/{section_id}/subjects")
@router.delete("/sections/{section_id}/subjects")
async def block_section_subject_mutation(section_id: str):
    raise HTTPException(
        status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
        detail="CRITICAL RULE ENFORCED: Subjects are mapped at the CLASS level, never at the SECTION level. Sections strictly inherit their parent Class's subject mapping.",
    )
