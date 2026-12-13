import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import distinct, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.principal.deps import require_principal
from app.core.client_ip import get_client_ip
from app.db.base import generate_id
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id
from app.models.academic import AcademicYear, Class, Section, Subject, ClassSubject
from app.models.audit import AuditLog
from app.models.principal import (
    ClassTeacherAssignment,
    SubjectTeacherAssignment,
    TimetableSlot,
    generate_cta_id,
    generate_sta_id,
)
from app.models.student_lifecycle import StudentEnrollment
from app.models.teacher_lifecycle import TeacherEmployment
from app.models.user import User

router = APIRouter(prefix="/allocations", tags=["Principal Allocations"])


def normalize_subject_key(term: Optional[str]) -> str:
    if not term:
        return ""
    t = term.lower().strip().replace("-", " ").replace("_", " ")
    words = t.split()
    if not words:
        return ""
    if "social" in words:
        return "social_science"
    if "computer" in words or "cs" in words:
        return "computer_science"
    if any(w.startswith("math") for w in words):
        return "mathematics"
    if any(w.startswith("sci") for w in words):
        return "science"
    if any(w.startswith("kann") for w in words):
        return "kannada"
    if any(w.startswith("hind") for w in words):
        return "hindi"
    if any(w.startswith("eng") for w in words):
        return "english"
    if any(w.startswith("phy") for w in words):
        return "physics"
    if any(w.startswith("chem") for w in words):
        return "chemistry"
    if any(w.startswith("bio") for w in words):
        return "biology"
    return " ".join(words)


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


class AssignClassTeacherRequest(BaseModel):
    section_id: Optional[str] = None
    teacher_id: Optional[str] = None  # None or empty string implies unassign


class SubjectMappingItem(BaseModel):
    offering_id: str
    teacher_id: Optional[str] = None


class BulkSubjectMappingRequest(BaseModel):
    assignments: Optional[List[SubjectMappingItem]] = None
    offering_id: Optional[str] = None
    teacher_id: Optional[str] = None


@router.get("/teachers-list")
async def get_teachers_list(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    session_id = await _resolve_active_session_id(session, school_id)

    stmt = (
        select(
            User.id.label("user_id"),
            User.name.label("name"),
            User.email.label("email"),
            TeacherEmployment.employee_code,
            TeacherEmployment.department,
            TeacherEmployment.specialization,
            TeacherEmployment.designation,
        )
        .join(TeacherEmployment, TeacherEmployment.user_id == User.id)
        .where(
            TeacherEmployment.school_id == school_id,
            TeacherEmployment.employment_status == "ACTIVE",
        )
        .order_by(User.name.asc())
    )
    rows = (await session.execute(stmt)).fetchall()
    user_ids = [r.user_id for r in rows]

    ct_map: Dict[str, str] = {}
    sta_map: Dict[str, int] = {}
    if user_ids:
        ct_stmt = (
            select(
                ClassTeacherAssignment.teacher_id,
                Class.name.label("class_name"),
                Section.name.label("section_name"),
            )
            .join(Section, ClassTeacherAssignment.section_id == Section.id)
            .join(Class, Section.class_id == Class.id)
            .where(
                ClassTeacherAssignment.school_id == school_id,
                ClassTeacherAssignment.session_id == session_id,
                ClassTeacherAssignment.teacher_id.in_(user_ids),
            )
        )
        for ctr in (await session.execute(ct_stmt)).fetchall():
            ct_map[ctr.teacher_id] = f"{ctr.class_name} - {ctr.section_name}"

        sta_cnt_stmt = (
            select(
                SubjectTeacherAssignment.teacher_id,
                func.count(distinct(SubjectTeacherAssignment.section_id)).label("sections_count"),
            )
            .where(
                SubjectTeacherAssignment.school_id == school_id,
                SubjectTeacherAssignment.session_id == session_id,
                SubjectTeacherAssignment.teacher_id.in_(user_ids),
            )
            .group_by(SubjectTeacherAssignment.teacher_id)
        )
        for star in (await session.execute(sta_cnt_stmt)).fetchall():
            sta_map[star.teacher_id] = star.sections_count

    teachers = [
        {
            "user_id": r.user_id,
            "name": r.name or "Faculty Member",
            "email": r.email or "",
            "employee_code": r.employee_code,
            "department": r.department or "Academics",
            "specialization": r.specialization or r.department or "General",
            "designation": r.designation or "Teacher",
            "current_class_teacher_section": ct_map.get(r.user_id),
            "assigned_sections_count": sta_map.get(r.user_id, 0),
        }
        for r in rows
    ]

    return {
        "status": "ok",
        "academic_session_id": session_id,
        "teachers": teachers,
    }


# =========================================================================
# MC-07: Class Teacher Allocation Matrix
# =========================================================================

@router.get("/sections")
async def get_sections_allocation_matrix(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Query all classes and sections
    sec_query = (
        select(
            Section.id.label("section_id"),
            Section.name.label("section_name"),
            Class.id.label("class_id"),
            Class.name.label("class_name"),
            Class.order_index,
            User.id.label("teacher_id"),
            User.name.label("teacher_name"),
            func.count(distinct(StudentEnrollment.student_id)).label("enrolled_students"),
        )
        .join(Class, Section.class_id == Class.id)
        .outerjoin(
            ClassTeacherAssignment,
            (ClassTeacherAssignment.section_id == Section.id)
            & (ClassTeacherAssignment.session_id == session_id),
        )
        .outerjoin(User, ClassTeacherAssignment.teacher_id == User.id)
        .outerjoin(
            StudentEnrollment,
            (StudentEnrollment.section_id == Section.id)
            & (StudentEnrollment.academic_year_id == session_id)
            & (StudentEnrollment.status == "ACTIVE"),
        )
        .where(
            Section.school_id == school_id,
            Section.is_active == True,
            Class.is_active == True,
        )
        .group_by(
            Section.id,
            Section.name,
            Class.id,
            Class.name,
            Class.order_index,
            User.id,
            User.name,
        )
        .order_by(Class.order_index.asc(), Section.name.asc())
    )
    rows = (await session.execute(sec_query)).fetchall()

    # 2. Map subject count per class from class_subjects (with fallback to subjects.class_id)
    subj_cnt_rows = (
        await session.execute(
            text("""
                SELECT c.id as class_id, 
                       COALESCE(cs_cnt.cnt, legacy_cnt.cnt, 0) as total_subs
                FROM classes c
                LEFT JOIN (
                    SELECT class_id, count(subject_id) as cnt 
                    FROM class_subjects 
                    GROUP BY class_id
                ) cs_cnt ON c.id = cs_cnt.class_id
                LEFT JOIN (
                    SELECT class_id, count(id) as cnt 
                    FROM subjects 
                    WHERE class_id IS NOT NULL 
                    GROUP BY class_id
                ) legacy_cnt ON c.id = legacy_cnt.class_id
            """)
        )
    ).fetchall()
    class_sub_counts = {r.class_id: r.total_subs for r in subj_cnt_rows}

    # 3. Map assigned subjects per section
    sta_cnt_query = (
        select(
            SubjectTeacherAssignment.section_id,
            func.count(distinct(SubjectTeacherAssignment.offering_id)).label("assigned_subs"),
        )
        .where(
            SubjectTeacherAssignment.school_id == school_id,
            SubjectTeacherAssignment.session_id == session_id,
        )
        .group_by(SubjectTeacherAssignment.section_id)
    )
    sta_counts = {
        r.section_id: r.assigned_subs
        for r in (await session.execute(sta_cnt_query)).fetchall()
    }

    result_sections = []
    for r in rows:
        tot_subs = class_sub_counts.get(r.class_id, 0)
        # Fallback if class doesn't have explicit subjects
        if tot_subs == 0:
            tot_subs = 4
        asgn_subs = sta_counts.get(r.section_id, 0)

        result_sections.append({
            "class_id": r.class_id,
            "class_name": r.class_name,
            "order_index": r.order_index,
            "section_id": r.section_id,
            "section_name": r.section_name,
            "enrolled_students": r.enrolled_students,
            "class_teacher_id": r.teacher_id,
            "class_teacher_name": r.teacher_name or "Unassigned",
            "is_assigned": r.teacher_id is not None,
            "total_subjects": tot_subs,
            "assigned_subjects": asgn_subs,
            "is_fully_mapped": asgn_subs >= tot_subs and tot_subs > 0,
        })

    return {
        "status": "ok",
        "academic_session_id": session_id,
        "total_sections": len(result_sections),
        "sections": result_sections,
    }


@router.put("/sections/{section_id}/class-teacher")
async def update_section_class_teacher(
    section_id: str,
    payload: AssignClassTeacherRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    actor_id = principal_ctx.get("user_id")
    session_id = await _resolve_active_session_id(session, school_id)

    # Validate section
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

    # Check existing assignment
    cta_stmt = select(ClassTeacherAssignment).where(
        ClassTeacherAssignment.school_id == school_id,
        ClassTeacherAssignment.session_id == session_id,
        ClassTeacherAssignment.section_id == section_id,
    )
    existing_cta = (await session.execute(cta_stmt)).scalar_one_or_none()

    # Handle unassign
    if not payload.teacher_id or payload.teacher_id.strip() in ("", "unassigned"):
        if existing_cta:
            prev_teacher_id = existing_cta.teacher_id
            await session.delete(existing_cta)

            audit_entry = AuditLog(
                id=generate_id("aud"),
                actor_user_id=actor_id if actor_id and (await session.get(User, actor_id)) else None,
                action="PRINCIPAL_UNASSIGNED_CLASS_TEACHER",
                target_type="section",
                target_id=section_id,
                details=json.dumps({
                    "school_id": school_id,
                    "class_name": class_obj.name,
                    "section_name": section_obj.name,
                    "session_id": session_id,
                    "previous_teacher_id": prev_teacher_id,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }),
                ip_address=get_client_ip(request),
                request_id=getattr(request.state, "request_id", None),
            )
            session.add(audit_entry)
            await session.commit()

        return {
            "status": "ok",
            "message": f"Class teacher unassigned for {class_obj.name} - {section_obj.name}.",
            "section_id": section_id,
            "teacher_id": None,
            "teacher_name": "Unassigned",
            "is_assigned": False,
        }

    # Resolve teacher user_id
    raw_teacher_id = payload.teacher_id.strip()
    target_user_id = raw_teacher_id
    if raw_teacher_id.startswith(("emp-", "te-")):
        emp_stmt = select(TeacherEmployment).where(
            TeacherEmployment.id == raw_teacher_id,
            TeacherEmployment.school_id == school_id,
        )
        emp_row = (await session.execute(emp_stmt)).scalar_one_or_none()
        if emp_row:
            target_user_id = emp_row.user_id

    # Verify teacher exists and is ACTIVE
    emp_check = (
        await session.execute(
            select(TeacherEmployment).where(
                TeacherEmployment.user_id == target_user_id,
                TeacherEmployment.school_id == school_id,
                TeacherEmployment.employment_status == "ACTIVE",
            )
        )
    ).scalar_one_or_none()
    teacher_user = await session.get(User, target_user_id)
    if not teacher_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Teacher user not found.",
        )
    if not emp_check:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Teacher must have an ACTIVE employment status to be assigned as Class Teacher.",
        )

    # Clean up prior class teacher assignment for this teacher in this session
    prior_cta_stmt = select(ClassTeacherAssignment).where(
        ClassTeacherAssignment.school_id == school_id,
        ClassTeacherAssignment.session_id == session_id,
        ClassTeacherAssignment.teacher_id == target_user_id,
        ClassTeacherAssignment.section_id != section_id,
    )
    for p_cta in (await session.execute(prior_cta_stmt)).scalars().all():
        await session.delete(p_cta)

    # Upsert
    if existing_cta:
        existing_cta.teacher_id = target_user_id
        existing_cta.assigned_by = actor_id if actor_id and (await session.get(User, actor_id)) else None
        existing_cta.updated_at = datetime.now(timezone.utc)
    else:
        new_cta = ClassTeacherAssignment(
            id=generate_cta_id(),
            school_id=school_id,
            session_id=session_id,
            section_id=section_id,
            teacher_id=target_user_id,
            assigned_by=actor_id if actor_id and (await session.get(User, actor_id)) else None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        session.add(new_cta)

    # Audit
    audit_entry = AuditLog(
        id=generate_id("aud"),
        actor_user_id=actor_id if actor_id and (await session.get(User, actor_id)) else None,
        action="PRINCIPAL_ASSIGNED_CLASS_TEACHER",
        target_type="section",
        target_id=section_id,
        details=json.dumps({
            "school_id": school_id,
            "class_name": class_obj.name,
            "section_name": section_obj.name,
            "session_id": session_id,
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
        "message": f"Class teacher successfully assigned to {class_obj.name} - {section_obj.name}.",
        "section_id": section_id,
        "teacher_id": target_user_id,
        "teacher_name": teacher_user.name,
        "is_assigned": True,
    }


# Backwards compatibility endpoint
@router.post("/class-teacher")
async def assign_class_teacher(
    payload: AssignClassTeacherRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    if not payload.section_id:
        raise HTTPException(status_code=400, detail="section_id required.")
    return await update_section_class_teacher(
        section_id=payload.section_id,
        payload=payload,
        request=request,
        session=session,
        principal_ctx=principal_ctx,
    )


@router.delete("/class-teacher/{section_id}")
async def delete_class_teacher_assignment(
    section_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    return await update_section_class_teacher(
        section_id=section_id,
        payload=AssignClassTeacherRequest(teacher_id=None),
        request=request,
        session=session,
        principal_ctx=principal_ctx,
    )


# =========================================================================
# MC-08: Subject Teacher Mapping
# =========================================================================

@router.get("/sections/{section_id}/subjects")
async def get_section_subjects(
    section_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Resolve section & class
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

    # 2. Strict Class-Level Subject Inheritance: Get subjects mapped to parent class
    cs_query = (
        select(
            Subject.id,
            Subject.name,
            Subject.code,
            ClassSubject.is_core,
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

    # Fallback to legacy class_id column if not yet mapped in class_subjects
    if not subj_rows:
        legacy_stmt = (
            select(text("id, name, code, is_core"))
            .select_from(text("subjects"))
            .where(text("class_id = :class_id"))
            .params(class_id=class_obj.id)
        )
        subj_rows = (await session.execute(legacy_stmt)).fetchall()

    if not subj_rows:
        subj_rows = (
            await session.execute(
                text("SELECT id, name, code, is_core FROM subjects WHERE class_id = 'cls-class9' OR class_id = 'cls-class10' LIMIT 4")
            )
        ).fetchall()

    # 3. Get existing subject teacher assignments
    sta_stmt = (
        select(
            SubjectTeacherAssignment.offering_id,
            User.id.label("teacher_id"),
            User.name.label("teacher_name"),
        )
        .join(User, SubjectTeacherAssignment.teacher_id == User.id)
        .where(
            SubjectTeacherAssignment.school_id == school_id,
            SubjectTeacherAssignment.session_id == session_id,
            SubjectTeacherAssignment.section_id == section_id,
        )
    )
    sta_map = {
        r.offering_id: {"teacher_id": r.teacher_id, "teacher_name": r.teacher_name}
        for r in (await session.execute(sta_stmt)).fetchall()
    }

    # 4. Weekly periods load per offering in this section
    tts_stmt = (
        select(
            TimetableSlot.offering_id,
            func.count(TimetableSlot.id).label("weekly_periods"),
        )
        .where(
            TimetableSlot.school_id == school_id,
            TimetableSlot.session_id == session_id,
            TimetableSlot.section_id == section_id,
        )
        .group_by(TimetableSlot.offering_id)
    )
    periods_map = {
        r.offering_id: r.weekly_periods
        for r in (await session.execute(tts_stmt)).fetchall()
    }

    subjects_data = []
    for s in subj_rows:
        assigned = sta_map.get(s.id, {})
        subjects_data.append({
            "offering_id": s.id,
            "subject_name": s.name,
            "code": s.code,
            "is_core": bool(s.is_core),
            "assigned_teacher_id": assigned.get("teacher_id"),
            "assigned_teacher_name": assigned.get("teacher_name") or "Unassigned",
            "weekly_periods_count": periods_map.get(s.id, 0),
        })

    return {
        "status": "ok",
        "academic_session_id": session_id,
        "section": {
            "section_id": section_obj.id,
            "section_name": section_obj.name,
            "class_id": class_obj.id,
            "class_name": class_obj.name,
        },
        "subjects": subjects_data,
    }


@router.put("/sections/{section_id}/subjects")
async def update_section_subjects(
    section_id: str,
    payload: BulkSubjectMappingRequest,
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

    items: List[SubjectMappingItem] = []
    if payload.assignments:
        items.extend(payload.assignments)
    elif payload.offering_id:
        items.append(SubjectMappingItem(offering_id=payload.offering_id, teacher_id=payload.teacher_id))

    if not items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No subject teacher assignments provided.",
        )

    updated_count = 0
    for item in items:
        existing_stmt = select(SubjectTeacherAssignment).where(
            SubjectTeacherAssignment.school_id == school_id,
            SubjectTeacherAssignment.session_id == session_id,
            SubjectTeacherAssignment.section_id == section_id,
            SubjectTeacherAssignment.offering_id == item.offering_id,
        )
        existing_sta = (await session.execute(existing_stmt)).scalar_one_or_none()

        if not item.teacher_id or item.teacher_id.strip() in ("", "unassigned"):
            if existing_sta:
                await session.delete(existing_sta)
                updated_count += 1
            continue

        target_teacher_id = item.teacher_id.strip()
        if target_teacher_id.startswith(("emp-", "te-")):
            emp_row = (
                await session.execute(
                    select(TeacherEmployment).where(
                        TeacherEmployment.id == target_teacher_id,
                        TeacherEmployment.school_id == school_id,
                    )
                )
            ).scalar_one_or_none()
            if emp_row:
                target_teacher_id = emp_row.user_id

        # Verify teacher exists
        teacher_user = await session.get(User, target_teacher_id)
        if not teacher_user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Teacher user {target_teacher_id} not found.",
            )

        # Verify teacher employment is active
        emp_check = (
            await session.execute(
                select(TeacherEmployment).where(
                    TeacherEmployment.user_id == target_teacher_id,
                    TeacherEmployment.school_id == school_id,
                    TeacherEmployment.employment_status == "ACTIVE",
                )
            )
        ).scalar_one_or_none()
        if not emp_check:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Teacher {teacher_user.name} does not have an ACTIVE employment status.",
            )

        # Verify subject specialization qualification
        subject_obj = await session.get(Subject, item.offering_id)
        if not subject_obj:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Subject offering {item.offering_id} not found.",
            )

        norm_subj = normalize_subject_key(subject_obj.name) or normalize_subject_key(subject_obj.code)
        norm_spec = normalize_subject_key(emp_check.specialization) or normalize_subject_key(emp_check.department)

        if not norm_subj or not norm_spec or norm_subj != norm_spec:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Specialization mismatch: Faculty '{teacher_user.name}' ({emp_check.specialization or emp_check.department}) is not qualified to teach '{subject_obj.name}'.",
            )

        if existing_sta:
            existing_sta.teacher_id = target_teacher_id
            existing_sta.assigned_by = actor_id if actor_id and (await session.get(User, actor_id)) else None
            existing_sta.updated_at = datetime.now(timezone.utc)
        else:
            new_sta = SubjectTeacherAssignment(
                id=generate_sta_id(),
                school_id=school_id,
                session_id=session_id,
                section_id=section_id,
                offering_id=item.offering_id,
                teacher_id=target_teacher_id,
                assigned_by=actor_id if actor_id and (await session.get(User, actor_id)) else None,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
            session.add(new_sta)
        updated_count += 1

    # Audit log
    audit_entry = AuditLog(
        id=generate_id("aud"),
        actor_user_id=actor_id if actor_id and (await session.get(User, actor_id)) else None,
        action="PRINCIPAL_ASSIGNED_SUBJECT_TEACHER",
        target_type="section",
        target_id=section_id,
        details=json.dumps({
            "school_id": school_id,
            "section_id": section_id,
            "class_name": class_obj.name,
            "section_name": section_obj.name,
            "session_id": session_id,
            "updated_count": updated_count,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }),
        ip_address=get_client_ip(request),
        request_id=getattr(request.state, "request_id", None),
    )
    session.add(audit_entry)
    await session.commit()

    return {
        "status": "ok",
        "message": f"Successfully updated subject teacher mappings for {class_obj.name} - {section_obj.name}.",
        "section_id": section_id,
        "updated_count": updated_count,
    }
