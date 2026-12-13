from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import distinct, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.principal.deps import require_principal
from app.core.client_ip import get_client_ip
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id
from app.models.academic import Class, ClassSubject, Section, Subject
from app.models.audit import AuditLog
from app.models.student_lifecycle import StudentEnrollment
from app.models.user import User

router = APIRouter(tags=["Principal Subjects & Class Mapping"])


def generate_cs_id() -> str:
    return f"cs-{uuid.uuid4().hex[:12]}"


def generate_audit_id() -> str:
    return f"aud-{uuid.uuid4().hex[:12]}"


class CreateSubjectPayload(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    code: str = Field(..., min_length=2, max_length=32)
    department: Optional[str] = "General"
    is_core: Optional[bool] = True


class UpdateSubjectPayload(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=100)
    code: Optional[str] = Field(None, min_length=2, max_length=32)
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
# 1. Subjects Management (Principal CRUD & Listing)
# =========================================================================

@router.get("/subjects")
@router.get("/subjects/global")
async def get_global_subjects(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"

    stmt = (
        select(Subject)
        .where(Subject.school_id == school_id, Subject.is_active == True)
        .order_by(Subject.name.asc())
    )
    res = await session.execute(stmt)
    subjects = res.scalars().all()

    return {
        "status": "ok",
        "total": len(subjects),
        "subjects": [
            {
                "id": s.id,
                "name": s.name,
                "code": s.code,
                "department": s.department or "General",
                "is_active": s.is_active,
                "is_core": s.is_core,
            }
            for s in subjects
        ],
    }


@router.post("/subjects", status_code=status.HTTP_201_CREATED)
async def create_principal_subject(
    payload: CreateSubjectPayload,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    actor_id = principal_ctx.get("user_id")

    clean_code = payload.code.strip().upper()
    clean_name = payload.name.strip()

    # Check duplicate code in school
    dup_stmt = select(Subject).where(
        Subject.school_id == school_id,
        func.upper(Subject.code) == clean_code,
    )
    if (await session.execute(dup_stmt)).scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Subject with code '{clean_code}' already exists.",
        )

    sub_id = f"sub-{uuid.uuid4().hex[:10]}"
    slug = clean_name.lower().replace(" ", "-")
    new_sub = Subject(
        id=sub_id,
        school_id=school_id,
        name=clean_name,
        slug=slug,
        code=clean_code,
        department=payload.department or "General",
        is_core=payload.is_core if payload.is_core is not None else True,
        is_active=True,
        created_at=datetime.now(timezone.utc),
    )
    session.add(new_sub)

    # Audit log
    audit_entry = AuditLog(
        id=generate_audit_id(),
        actor_user_id=actor_id if actor_id and (await session.get(User, actor_id)) else None,
        action="PRINCIPAL_CREATED_SUBJECT",
        target_type="subject",
        target_id=sub_id,
        details=json.dumps({
            "school_id": school_id,
            "subject_name": clean_name,
            "subject_code": clean_code,
            "department": payload.department,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }),
        ip_address=get_client_ip(request),
        request_id=getattr(request.state, "request_id", None),
    )
    session.add(audit_entry)
    await session.commit()

    return {
        "status": "ok",
        "message": f"Subject '{clean_name}' created successfully.",
        "subject": {
            "id": new_sub.id,
            "name": new_sub.name,
            "code": new_sub.code,
            "department": new_sub.department,
            "is_core": new_sub.is_core,
            "is_active": new_sub.is_active,
        },
    }


@router.delete("/subjects/{subject_id}")
async def delete_principal_subject(
    subject_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    actor_id = principal_ctx.get("user_id")

    sub = await session.get(Subject, subject_id)
    if not sub or sub.school_id != school_id:
        raise HTTPException(status_code=404, detail="Subject not found.")

    # 1. Remove class_subjects mappings
    await session.execute(
        text("DELETE FROM class_subjects WHERE subject_id = :sid AND school_id = :sch"),
        {"sid": subject_id, "sch": school_id},
    )

    # 2. Remove timetable slots referencing this subject
    await session.execute(
        text("DELETE FROM timetable_slots WHERE offering_id = :sid AND school_id = :sch"),
        {"sid": subject_id, "sch": school_id},
    )

    # 3. Remove subject teacher assignments
    await session.execute(
        text("DELETE FROM subject_teacher_assignments WHERE offering_id = :sid AND school_id = :sch"),
        {"sid": subject_id, "sch": school_id},
    )

    # 4. Permanently hard-delete the subject record so it never resurrects
    await session.delete(sub)

    # Audit log
    audit_entry = AuditLog(
        id=generate_audit_id(),
        actor_user_id=actor_id if actor_id and (await session.get(User, actor_id)) else None,
        action="PRINCIPAL_DELETED_SUBJECT",
        target_type="subject",
        target_id=subject_id,
        details=json.dumps({
            "school_id": school_id,
            "subject_id": subject_id,
            "subject_name": sub.name,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }),
        ip_address=get_client_ip(request),
        request_id=getattr(request.state, "request_id", None),
    )
    session.add(audit_entry)
    await session.commit()

    return {"status": "ok", "message": f"Subject '{sub.name}' deleted successfully."}



# =========================================================================
# 2. Classes List with Subject Counts
# =========================================================================

@router.get("/classes")
async def get_classes_summary(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"

    # Query all classes for this school
    cls_stmt = (
        select(Class)
        .where(Class.school_id == school_id)
        .order_by(Class.created_at.asc())
    )
    classes = (await session.execute(cls_stmt)).scalars().all()

    # Get section count per class
    sec_stmt = (
        select(Section.class_id, func.count(Section.id).label("sec_count"))
        .where(Section.school_id == school_id)
        .group_by(Section.class_id)
    )
    sec_map = {r.class_id: r.sec_count for r in (await session.execute(sec_stmt)).fetchall()}

    # Get mapped subject count per class
    cs_stmt = (
        select(ClassSubject.class_id, func.count(ClassSubject.id).label("sub_count"))
        .where(ClassSubject.school_id == school_id)
        .group_by(ClassSubject.class_id)
    )
    cs_map = {r.class_id: r.sub_count for r in (await session.execute(cs_stmt)).fetchall()}

    return {
        "status": "ok",
        "classes": [
            {
                "id": c.id,
                "name": c.name,
                "code": getattr(c, "code", c.name.lower().replace(" ", "-")),
                "section_count": sec_map.get(c.id, 0),
                "mapped_subjects_count": cs_map.get(c.id, 0),
            }
            for c in classes
        ],
    }


# =========================================================================
# 3. Class Subject Mapping (Get & Edit)
# =========================================================================

@router.get("/classes/{class_id}/subjects")
async def get_class_subjects(
    class_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"

    cls_obj = await session.get(Class, class_id)
    if not cls_obj or cls_obj.school_id != school_id:
        raise HTTPException(status_code=404, detail=f"Class {class_id} not found.")

    # 1. Mapped subjects for this class
    mapped_stmt = (
        select(
            Subject.id,
            Subject.name,
            Subject.code,
            Subject.department,
            ClassSubject.is_core,
            ClassSubject.weekly_periods,
            ClassSubject.created_at,
        )
        .join(ClassSubject, Subject.id == ClassSubject.subject_id)
        .where(
            ClassSubject.class_id == class_id,
            ClassSubject.school_id == school_id,
            Subject.is_active == True,
        )
        .order_by(ClassSubject.is_core.desc(), Subject.name.asc())
    )
    mapped_rows = (await session.execute(mapped_stmt)).fetchall()

    mapped_list = [
        {
            "subject_id": r.id,
            "name": r.name,
            "code": r.code,
            "department": r.department or "General",
            "is_core": bool(r.is_core),
            "weekly_periods": r.weekly_periods or 4,
        }
        for r in mapped_rows
    ]
    mapped_ids = {r.id for r in mapped_rows}

    # 2. Available global subjects
    all_stmt = (
        select(Subject)
        .where(Subject.school_id == school_id, Subject.is_active == True)
        .order_by(Subject.name.asc())
    )
    all_subjects = (await session.execute(all_stmt)).scalars().all()

    available_list = [
        {
            "id": s.id,
            "name": s.name,
            "code": s.code,
            "department": s.department or "General",
            "is_mapped": s.id in mapped_ids,
        }
        for s in all_subjects
    ]

    # 3. Sections that will inherit this mapping
    sec_stmt = (
        select(Section.id, Section.name)
        .where(Section.class_id == class_id, Section.school_id == school_id)
        .order_by(Section.name.asc())
    )
    sections = [
        {"id": r.id, "name": r.name}
        for r in (await session.execute(sec_stmt)).fetchall()
    ]

    return {
        "status": "ok",
        "class_id": cls_obj.id,
        "class_name": cls_obj.name,
        "mapped_subjects": mapped_list,
        "available_global_subjects": available_list,
        "inheriting_sections": sections,
    }


@router.put("/classes/{class_id}/subjects")
async def update_class_subjects(
    class_id: str,
    payload: ClassSubjectBulkUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    actor_id = principal_ctx.get("user_id")

    cls_obj = await session.get(Class, class_id)
    if not cls_obj or cls_obj.school_id != school_id:
        raise HTTPException(status_code=404, detail=f"Class {class_id} not found.")

    target_items: List[ClassSubjectItem] = []
    if payload.assignments:
        target_items = payload.assignments
    elif payload.subject_ids is not None:
        target_items = [ClassSubjectItem(subject_id=sid) for sid in payload.subject_ids]

    # Validate that all requested subjects exist
    requested_ids = [item.subject_id for item in target_items]
    if requested_ids:
        check_stmt = select(Subject.id).where(
            Subject.id.in_(requested_ids),
            Subject.school_id == school_id,
            Subject.is_active == True,
        )
        existing_ids = set((await session.execute(check_stmt)).scalars().all())
        missing_ids = set(requested_ids) - existing_ids
        if missing_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid or inactive subjects: {', '.join(missing_ids)}",
            )

    # Delete existing mappings for this class
    await session.execute(
        text("DELETE FROM class_subjects WHERE class_id = :class_id AND school_id = :school_id"),
        {"class_id": class_id, "school_id": school_id},
    )

    # Insert new mappings
    new_records = []
    for item in target_items:
        new_cs = ClassSubject(
            id=generate_cs_id(),
            school_id=school_id,
            class_id=class_id,
            subject_id=item.subject_id,
            is_core=item.is_core if item.is_core is not None else True,
            weekly_periods=item.weekly_periods or 4,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        session.add(new_cs)
        new_records.append(new_cs)

    # Audit Trail
    audit_entry = AuditLog(
        id=generate_audit_id(),
        actor_user_id=actor_id if actor_id and (await session.get(User, actor_id)) else None,
        action="PRINCIPAL_UPDATED_CLASS_SUBJECTS",
        target_type="class",
        target_id=class_id,
        details=json.dumps({
            "school_id": school_id,
            "class_id": class_id,
            "class_name": cls_obj.name,
            "subject_ids": requested_ids,
            "mapped_count": len(new_records),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }),
        ip_address=get_client_ip(request),
        request_id=getattr(request.state, "request_id", None),
    )
    session.add(audit_entry)
    await session.commit()

    return {
        "status": "ok",
        "class_id": class_id,
        "class_name": cls_obj.name,
        "mapped_count": len(new_records),
        "message": f"Successfully mapped {len(new_records)} subjects to {cls_obj.name}. All sections inherit this curriculum.",
    }


# =========================================================================
# 4. Strict Section Inheritance (Read-Only) & Mutation Block
# =========================================================================

@router.get("/sections/{section_id}/subjects")
async def get_section_inherited_subjects(
    section_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"

    sec_stmt = (
        select(Section, Class)
        .join(Class, Section.class_id == Class.id)
        .where(Section.id == section_id, Section.school_id == school_id)
    )
    sec_row = (await session.execute(sec_stmt)).first()
    if not sec_row:
        raise HTTPException(status_code=404, detail=f"Section {section_id} not found.")

    section_obj, class_obj = sec_row

    # Dynamically resolve subjects via parent class_id (STRICT INHERITANCE)
    cs_query = (
        select(
            Subject.id,
            Subject.name,
            Subject.code,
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
    subj_rows = (await session.execute(cs_query)).fetchall()

    inherited_subjects = [
        {
            "subject_id": r.id,
            "name": r.name,
            "code": r.code,
            "department": r.department or "General",
            "is_core": bool(r.is_core),
            "weekly_periods": r.weekly_periods or 4,
            "inherited_from_class_id": class_obj.id,
            "inherited_from_class_name": class_obj.name,
        }
        for r in subj_rows
    ]

    return {
        "status": "ok",
        "section_id": section_obj.id,
        "section_name": section_obj.name,
        "class_id": class_obj.id,
        "class_name": class_obj.name,
        "is_read_only": True,
        "inheritance_source": "CLASS",
        "inherited_subjects": inherited_subjects,
    }


# STRICT BUSINESS RULE: Direct Section-Level Subject Modification Blocked
@router.post("/sections/{section_id}/subjects")
async def block_section_subject_create(section_id: str):
    raise HTTPException(
        status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
        detail="CRITICAL BUSINESS RULE: Sections strictly inherit subjects from parent Class. Direct section subject creation is prohibited. Use /api/v1/principal/classes/{class_id}/subjects instead.",
    )


@router.put("/sections/{section_id}/subjects/direct")
async def block_section_subject_direct_update(section_id: str):
    raise HTTPException(
        status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
        detail="CRITICAL BUSINESS RULE: Sections strictly inherit subjects from parent Class. Direct section subject modification is prohibited.",
    )


@router.delete("/sections/{section_id}/subjects")
async def block_section_subject_delete(section_id: str):
    raise HTTPException(
        status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
        detail="CRITICAL BUSINESS RULE: Direct section subject deletion is prohibited. Manage subjects at Class level.",
    )
