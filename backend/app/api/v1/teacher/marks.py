import math
from datetime import datetime, date
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, distinct, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.teacher.deps import require_teacher
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.academic import (
    AcademicYear,
    Class,
    ClassSubject,
    GradeScale,
    GradeScaleRule,
    GradeScaleVersion,
    Section,
    Subject,
)
from app.models.audit import AuditLog
from app.models.principal import (
    ClassTeacherAssignment,
    StudentAssessmentMark,
    StudentAttendanceRecord,
    StudentTermRemark,
    SubjectTeacherAssignment,
)
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.user import User

router = APIRouter(prefix="/marks", tags=["Teacher Marks & Grading Ledger"])


# -----------------------------------------------------------------------------
# Pydantic Schemas
# -----------------------------------------------------------------------------
class StudentMarkRecordInput(BaseModel):
    student_id: str
    marks_obtained: Optional[float] = None
    is_absent: bool = False
    remarks: Optional[str] = None


class MarksSubmitPayload(BaseModel):
    section_id: str
    subject_id: str
    assessment_name: str
    max_marks: float = Field(default=100.0, gt=0)
    records: List[StudentMarkRecordInput]


class StudentRemarkItem(BaseModel):
    student_id: str
    remarks: str = Field(..., max_length=500)


class BroadsheetRemarksPayload(BaseModel):
    section_id: str
    assessment_name: str = "Mid-Term"
    remarks_list: List[StudentRemarkItem]


# -----------------------------------------------------------------------------
# Internal Helpers
# -----------------------------------------------------------------------------
async def _resolve_active_session_id(session: AsyncSession, school_id: str) -> str:
    stmt = (
        select(AcademicYear.id)
        .where(
            AcademicYear.school_id == school_id,
            or_(
                AcademicYear.status == "ACTIVE",
                text("academic_years.status::text = 'ACTIVE'"),
            ),
        )
        .order_by(AcademicYear.created_at.desc())
        .limit(1)
    )
    ay_id = await session.scalar(stmt)
    if ay_id:
        return ay_id
    stmt_any = (
        select(AcademicYear.id)
        .where(AcademicYear.school_id == school_id)
        .order_by(AcademicYear.created_at.desc())
        .limit(1)
    )
    ay_id = await session.scalar(stmt_any)
    return ay_id or "ay-2026-2027"


async def _verify_subject_teacher_guard(
    session: AsyncSession,
    teacher_id: str,
    school_id: str,
    section_id: str,
    subject_id: str,
    session_id: str,
) -> bool:
    """
    Enforces strict Subject Teacher authorization.
    Even if the teacher is a Class Teacher, they MUST have a SubjectTeacherAssignment
    for this subject and section to access or mutate marks.
    """
    stmt = (
        select(SubjectTeacherAssignment.id)
        .where(
            SubjectTeacherAssignment.school_id == school_id,
            SubjectTeacherAssignment.teacher_id == teacher_id,
            SubjectTeacherAssignment.section_id == section_id,
            SubjectTeacherAssignment.offering_id == subject_id,
            SubjectTeacherAssignment.session_id == session_id,
        )
        .limit(1)
    )
    res = await session.execute(stmt)
    if not res.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You are not assigned to teach this subject in this section.",
        )
    return True


async def _get_published_grade_rules(session: AsyncSession, school_id: str) -> List[GradeScaleRule]:
    """
    Resolves published grade scale rules, or falls back to any active version rules.
    """
    stmt = (
        select(GradeScaleRule)
        .join(GradeScaleVersion, GradeScaleRule.grade_scale_version_id == GradeScaleVersion.id)
        .join(GradeScale, GradeScaleVersion.grade_scale_id == GradeScale.id)
        .where(
            GradeScale.school_id == school_id,
            or_(
                GradeScaleVersion.status == "PUBLISHED",
                text("grade_scale_versions.status::text = 'PUBLISHED'"),
            ),
        )
        .order_by(GradeScaleRule.sort_order.asc(), GradeScaleRule.mark_from.desc())
    )
    res = await session.execute(stmt)
    rules = list(res.scalars().all())
    if rules:
        return rules

    # Fallback to any published or existing version scoped strictly to this school
    stmt_any = (
        select(GradeScaleRule)
        .join(GradeScaleVersion, GradeScaleRule.grade_scale_version_id == GradeScaleVersion.id)
        .join(GradeScale, GradeScaleVersion.grade_scale_id == GradeScale.id)
        .where(GradeScale.school_id == school_id)
        .order_by(GradeScaleRule.sort_order.asc(), GradeScaleRule.mark_from.desc())
    )
    res_any = await session.execute(stmt_any)
    return list(res_any.scalars().all())


def _resolve_grade(percentage: float, rules: List[GradeScaleRule]) -> Tuple[str, float]:
    """
    Deterministically resolves letter grade and grade point from rules or Indian/CBSE standards.
    """
    if rules:
        for r in rules:
            min_m = float(r.mark_from)
            max_m = float(r.mark_to)
            # Bound check with 2 decimal precision tolerance
            if min_m <= percentage <= max_m or (min_m <= math.floor(percentage * 100) / 100 <= max_m):
                return r.grade_label, float(r.grade_point)

    # Standard Indian Board Fallback Scale
    if percentage >= 90.0:
        return "A+", 10.0
    elif percentage >= 80.0:
        return "A", 9.0
    elif percentage >= 70.0:
        return "B+", 8.0
    elif percentage >= 60.0:
        return "B", 7.0
    elif percentage >= 50.0:
        return "C", 6.0
    elif percentage >= 33.0:
        return "D", 4.0
    else:
        return "F", 0.0


# -----------------------------------------------------------------------------
# MC-T07: Subject Assessment Selector & Metadata Endpoint
# -----------------------------------------------------------------------------
@router.get("/metadata")
async def get_teacher_marks_metadata(
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Retrieves authorized subjects & sections for marks ledger selection,
    available assessment terms, active academic session, and published grade scale bands.
    """
    school_id = teacher.get("school_id") or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Fetch Academic Session Info
    ay_obj = await session.get(AcademicYear, session_id)
    session_info = {
        "id": session_id,
        "name": ay_obj.name if ay_obj else "2026-2027",
    }

    # 2. Fetch Teacher's Subject-Section Allocations
    stmt_alloc = (
        select(
            Section.id.label("section_id"),
            Section.name.label("section_name"),
            Class.id.label("class_id"),
            Class.name.label("class_name"),
            Subject.id.label("subject_id"),
            Subject.name.label("subject_name"),
            Subject.code.label("subject_code"),
        )
        .select_from(SubjectTeacherAssignment)
        .join(Section, SubjectTeacherAssignment.section_id == Section.id)
        .join(Class, Section.class_id == Class.id)
        .join(Subject, SubjectTeacherAssignment.offering_id == Subject.id)
        .where(
            SubjectTeacherAssignment.school_id == school_id,
            SubjectTeacherAssignment.teacher_id == teacher_id,
            SubjectTeacherAssignment.session_id == session_id,
        )
        .order_by(Class.name.asc(), Section.name.asc(), Subject.name.asc())
    )
    alloc_rows = (await session.execute(stmt_alloc)).fetchall()

    sections_and_subjects = [
        {
            "section_id": r.section_id,
            "section_name": r.section_name,
            "class_id": r.class_id,
            "class_name": r.class_name,
            "subject_id": r.subject_id,
            "subject_name": r.subject_name,
            "subject_code": r.subject_code,
            "display_label": f"{r.class_name} - {r.section_name} ({r.subject_name})",
        }
        for r in alloc_rows
    ]

    # 3. Standard Assessment Categories
    assessments = [
        {"id": "FA-1", "name": "Formative Assessment 1 (FA-1)"},
        {"id": "FA-2", "name": "Formative Assessment 2 (FA-2)"},
        {"id": "Mid-Term", "name": "Mid-Term Examination"},
        {"id": "SA-1", "name": "Summative Assessment 1 (SA-1)"},
        {"id": "Final Exam", "name": "Final Annual Examination"},
    ]

    # 4. Grade Scale Bands
    rules = await _get_published_grade_rules(session, school_id)
    if rules:
        grade_scale = [
            {
                "grade_letter": r.grade_label,
                "min_percentage": float(r.mark_from),
                "max_percentage": float(r.mark_to),
                "grade_point": float(r.grade_point),
                "remark": r.remark,
            }
            for r in rules
        ]
    else:
        grade_scale = [
            {"grade_letter": "A+", "min_percentage": 90.0, "max_percentage": 100.0, "grade_point": 10.0, "remark": "Outstanding"},
            {"grade_letter": "A", "min_percentage": 80.0, "max_percentage": 89.99, "grade_point": 9.0, "remark": "Excellent"},
            {"grade_letter": "B+", "min_percentage": 70.0, "max_percentage": 79.99, "grade_point": 8.0, "remark": "Very Good"},
            {"grade_letter": "B", "min_percentage": 60.0, "max_percentage": 69.99, "grade_point": 7.0, "remark": "Good"},
            {"grade_letter": "C", "min_percentage": 50.0, "max_percentage": 59.99, "grade_point": 6.0, "remark": "Average"},
            {"grade_letter": "D", "min_percentage": 33.0, "max_percentage": 49.99, "grade_point": 4.0, "remark": "Pass"},
            {"grade_letter": "F", "min_percentage": 0.0, "max_percentage": 32.99, "grade_point": 0.0, "remark": "Needs Improvement"},
        ]

    return {
        "status": "success",
        "data": {
            "academic_session": session_info,
            "sections_and_subjects": sections_and_subjects,
            "assessments": assessments,
            "grade_scale": grade_scale,
        },
    }


# -----------------------------------------------------------------------------
# MC-T08: Marks Entry Ledger & Real-Time Resolution Endpoint
# -----------------------------------------------------------------------------
@router.get("/sheet")
async def get_teacher_marks_sheet(
    section_id: str = Query(..., description="Target section ID"),
    subject_id: str = Query(..., description="Target subject/offering ID"),
    assessment_name: str = Query(..., description="Target assessment term name (e.g. Mid-Term)"),
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Renders the scoped Marks Entry Ledger for the assigned subject teacher.
    Computes real-time grading and class telemetry statistics.
    Strictly forbids unassigned teachers (403 Forbidden).
    """
    school_id = teacher.get("school_id") or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Enforce STRICT Subject Teacher Guard (403 if unassigned)
    await _verify_subject_teacher_guard(
        session=session,
        teacher_id=teacher_id,
        school_id=school_id,
        section_id=section_id,
        subject_id=subject_id,
        session_id=session_id,
    )

    # 2. Get Section and Class metadata
    sec = await session.get(Section, section_id)
    if not sec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")
    cls_obj = await session.get(Class, sec.class_id)
    class_name = cls_obj.name if cls_obj else "Class"

    subj = await session.get(Subject, subject_id)
    subject_name = subj.name if subj else "Subject"

    # 3. Query all actively enrolled students in section
    stmt_enr = (
        select(
            StudentEnrollment.student_id,
            StudentEnrollment.roll_number,
            StudentProfile.admission_number,
            StudentProfile.full_name.label("profile_name"),
            User.name.label("user_name"),
        )
        .join(StudentProfile, StudentEnrollment.student_id == StudentProfile.id)
        .outerjoin(User, StudentProfile.user_id == User.id)
        .where(
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.section_id == section_id,
            StudentEnrollment.status == "ACTIVE",
        )
        .order_by(
            StudentEnrollment.roll_number.asc().nulls_last(),
            StudentProfile.admission_number.asc(),
        )
    )
    student_rows = (await session.execute(stmt_enr)).fetchall()

    student_ids = [r.student_id for r in student_rows]

    # 4. Query Existing Assessment Marks
    existing_marks_map: Dict[str, StudentAssessmentMark] = {}
    if student_ids:
        stmt_marks = select(StudentAssessmentMark).where(
            StudentAssessmentMark.school_id == school_id,
            StudentAssessmentMark.session_id == session_id,
            StudentAssessmentMark.section_id == section_id,
            StudentAssessmentMark.offering_id == subject_id,
            StudentAssessmentMark.term_name == assessment_name,
            StudentAssessmentMark.student_id.in_(student_ids),
        )
        for m in (await session.execute(stmt_marks)).scalars().all():
            existing_marks_map[m.student_id] = m

    # 5. Build Student Ledger Rows & Telemetry Counters
    rules = await _get_published_grade_rules(session, school_id)

    total_students = len(student_rows)
    evaluated_count = 0
    absent_count = 0
    present_evaluated_count = 0
    total_obtained_marks = 0.0
    highest_marks = 0.0
    lowest_marks = 1000.0
    pass_count = 0
    fail_count = 0
    max_marks_detected = 100.0

    student_entries = []

    for r in student_rows:
        sid = r.student_id
        st_name = r.profile_name or r.user_name or "Student"
        mark_obj = existing_marks_map.get(sid)

        is_absent = False
        marks_obtained: Optional[float] = None
        current_max: float = 100.0
        grade_letter: Optional[str] = None
        grade_point: Optional[float] = None
        percentage: Optional[float] = None

        if mark_obj:
            evaluated_count += 1
            current_max = float(mark_obj.max_marks)
            max_marks_detected = current_max
            if mark_obj.grade_letter == "AB":
                is_absent = True
                absent_count += 1
                grade_letter = "AB"
                grade_point = 0.0
                marks_obtained = 0.0
                percentage = 0.0
            else:
                marks_obtained = float(mark_obj.marks_obtained)
                percentage = round((marks_obtained / current_max) * 100.0, 2) if current_max > 0 else 0.0
                grade_letter = mark_obj.grade_letter
                grade_point = float(mark_obj.grade_point) if mark_obj.grade_point is not None else None

                present_evaluated_count += 1
                total_obtained_marks += marks_obtained
                if marks_obtained > highest_marks:
                    highest_marks = marks_obtained
                if marks_obtained < lowest_marks:
                    lowest_marks = marks_obtained

                if percentage >= 33.0:
                    pass_count += 1
                else:
                    fail_count += 1

        student_entries.append({
            "student_id": sid,
            "roll_number": r.roll_number,
            "admission_number": r.admission_number,
            "student_name": st_name,
            "is_absent": is_absent,
            "marks_obtained": marks_obtained,
            "max_marks": current_max,
            "percentage": percentage,
            "grade_letter": grade_letter,
            "grade_point": grade_point,
            "remarks": None,
        })

    class_avg_marks = round(total_obtained_marks / present_evaluated_count, 2) if present_evaluated_count > 0 else 0.0
    class_avg_pct = round((class_avg_marks / max_marks_detected) * 100.0, 2) if max_marks_detected > 0 else 0.0
    final_lowest_marks = lowest_marks if present_evaluated_count > 0 else 0.0

    summary = {
        "total_students": total_students,
        "evaluated_count": evaluated_count,
        "absent_count": absent_count,
        "class_average_marks": class_avg_marks,
        "class_average_percentage": class_avg_pct,
        "highest_marks": highest_marks,
        "lowest_marks": final_lowest_marks,
        "pass_count": pass_count,
        "fail_count": fail_count,
    }

    return {
        "status": "success",
        "data": {
            "section_id": section_id,
            "section_name": sec.name,
            "class_name": class_name,
            "subject_id": subject_id,
            "subject_name": subject_name,
            "assessment_name": assessment_name,
            "max_marks": max_marks_detected,
            "summary": summary,
            "students": student_entries,
        },
    }


# -----------------------------------------------------------------------------
# MC-T08: Atomic Batch Upsert & Audit Logging
# -----------------------------------------------------------------------------
@router.post("/submit")
async def submit_teacher_marks(
    payload: MarksSubmitPayload,
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Submits and atomically upserts marks ledger entries into student_assessment_marks.
    Resolves letter grade and grade point in real time.
    Strictly verifies subject teacher authorization and creates audit log.
    """
    school_id = teacher.get("school_id") or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Enforce STRICT Subject Teacher Guard (403 if unassigned)
    await _verify_subject_teacher_guard(
        session=session,
        teacher_id=teacher_id,
        school_id=school_id,
        section_id=payload.section_id,
        subject_id=payload.subject_id,
        session_id=session_id,
    )

    # 2. Get Section for validation
    sec = await session.get(Section, payload.section_id)
    if not sec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")

    # 3. Get published grade scale rules
    rules = await _get_published_grade_rules(session, school_id)

    # 4. Verify all student IDs exist in section
    stmt_enr = select(StudentEnrollment.student_id).where(
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.section_id == payload.section_id,
        StudentEnrollment.status == "ACTIVE",
    )
    enrolled_sids = set((await session.execute(stmt_enr)).scalars().all())

    inserted_count = 0
    updated_count = 0

    for rec in payload.records:
        if rec.student_id not in enrolled_sids:
            continue

        if rec.is_absent:
            marks_val = 0.0
            grade_let = "AB"
            grade_pt = 0.0
        else:
            if rec.marks_obtained is None:
                continue
            if rec.marks_obtained < 0 or rec.marks_obtained > payload.max_marks:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Marks obtained ({rec.marks_obtained}) must be between 0 and {payload.max_marks} for student {rec.student_id}.",
                )
            marks_val = float(rec.marks_obtained)
            pct = round((marks_val / payload.max_marks) * 100.0, 2)
            grade_let, grade_pt = _resolve_grade(pct, rules)

        # Check existing row
        stmt_exist = select(StudentAssessmentMark).where(
            StudentAssessmentMark.school_id == school_id,
            StudentAssessmentMark.session_id == session_id,
            StudentAssessmentMark.student_id == rec.student_id,
            StudentAssessmentMark.offering_id == payload.subject_id,
            StudentAssessmentMark.term_name == payload.assessment_name,
        ).limit(1)
        exist_mark = (await session.execute(stmt_exist)).scalar_one_or_none()

        if exist_mark:
            exist_mark.marks_obtained = marks_val
            exist_mark.max_marks = payload.max_marks
            exist_mark.grade_letter = grade_let
            exist_mark.grade_point = grade_pt
            exist_mark.updated_at = datetime.utcnow()
            updated_count += 1
        else:
            new_mark = StudentAssessmentMark(
                school_id=school_id,
                session_id=session_id,
                section_id=payload.section_id,
                student_id=rec.student_id,
                offering_id=payload.subject_id,
                term_name=payload.assessment_name,
                marks_obtained=marks_val,
                max_marks=payload.max_marks,
                grade_letter=grade_let,
                grade_point=grade_pt,
            )
            session.add(new_mark)
            inserted_count += 1

    await session.flush()

    # 5. Audit Logging
    audit_action = "TEACHER_UPDATED_MARKS" if updated_count > 0 else "TEACHER_SUBMITTED_MARKS"
    audit = AuditLog(
        actor_user_id=teacher_id,
        action=audit_action,
        target_type="student_assessment_marks",
        target_id=f"{payload.section_id}:{payload.subject_id}:{payload.assessment_name}",
        details=f"Recorded marks for {inserted_count + updated_count} students ({inserted_count} new, {updated_count} updated). Max marks: {payload.max_marks}.",
    )
    session.add(audit)
    await session.flush()

    return {
        "status": "success",
        "message": f"Marks ledger successfully saved for {inserted_count + updated_count} students.",
        "data": {
            "section_id": payload.section_id,
            "subject_id": payload.subject_id,
            "assessment_name": payload.assessment_name,
            "inserted_count": inserted_count,
            "updated_count": updated_count,
            "total_evaluated": inserted_count + updated_count,
            "recorded_at": datetime.utcnow().isoformat(),
        },
    }


# -----------------------------------------------------------------------------
# MC-T09: Class Teacher Consolidated Section Broadsheet & Rank Matrix
# -----------------------------------------------------------------------------
@router.get("/consolidated-broadsheet")
async def get_consolidated_section_broadsheet(
    section_id: Optional[str] = Query(None, description="Target section ID (defaults to assigned homeroom section)"),
    assessment_name: Optional[str] = Query(None, description="Assessment/Term filter (default Mid-Term, or 'ALL')"),
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Renders the Class Teacher Consolidated Broadsheet (Students x Inherited Subjects matrix).
    Computes standard competition ranking (1, 2, 2, 4), overall percentage, grade resolution,
    and attendance correlation.
    Strictly restricted to the designated Class Teacher of the section (403 Forbidden).
    """
    school_id = teacher.get("school_id") or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Resolve & Verify Strict Class Teacher Authorization Guard
    if not section_id:
        stmt_cta = select(ClassTeacherAssignment.section_id).where(
            ClassTeacherAssignment.school_id == school_id,
            ClassTeacherAssignment.teacher_id == teacher_id,
            ClassTeacherAssignment.session_id == session_id,
        ).limit(1)
        found_sec_id = await session.scalar(stmt_cta)
        if not found_sec_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the designated Homeroom Class Teacher can access the consolidated section broadsheet",
            )
        section_id = found_sec_id
    else:
        stmt_check_cta = select(ClassTeacherAssignment.id).where(
            ClassTeacherAssignment.school_id == school_id,
            ClassTeacherAssignment.teacher_id == teacher_id,
            ClassTeacherAssignment.section_id == section_id,
            ClassTeacherAssignment.session_id == session_id,
        ).limit(1)
        cta_obj = await session.scalar(stmt_check_cta)
        if not cta_obj:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the designated Homeroom Class Teacher can access the consolidated section broadsheet",
            )

    target_term = assessment_name if assessment_name and assessment_name != "ALL" else "Mid-Term"

    # 2. Section & Parent Class Details
    sec = await session.get(Section, section_id)
    if not sec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")
    cls_obj = await session.get(Class, sec.class_id)
    class_name = cls_obj.name if cls_obj else "Class"

    # 3. Inherited Class Subjects
    stmt_subs = (
        select(
            Subject.id.label("subject_id"),
            Subject.name.label("subject_name"),
            Subject.code.label("subject_code"),
            ClassSubject.is_core,
        )
        .join(ClassSubject, Subject.id == ClassSubject.subject_id)
        .where(
            ClassSubject.class_id == sec.class_id,
            ClassSubject.school_id == school_id,
            Subject.is_active == True,
        )
        .order_by(ClassSubject.is_core.desc(), Subject.name.asc())
    )
    sub_rows = (await session.execute(stmt_subs)).fetchall()

    if not sub_rows:
        # Fallback to subjects assigned to this section via SubjectTeacherAssignment
        stmt_sta_subs = (
            select(
                Subject.id.label("subject_id"),
                Subject.name.label("subject_name"),
                Subject.code.label("subject_code"),
                Subject.is_core,
            )
            .join(SubjectTeacherAssignment, Subject.id == SubjectTeacherAssignment.offering_id)
            .where(
                SubjectTeacherAssignment.school_id == school_id,
                SubjectTeacherAssignment.section_id == section_id,
                Subject.is_active == True,
            )
            .distinct()
            .order_by(Subject.name.asc())
        )
        sub_rows = (await session.execute(stmt_sta_subs)).fetchall()

    # Map assigned teacher name & marks entered status for each subject
    subjects_meta = []
    subjects_pending_count = 0
    for sr in sub_rows:
        sub_id = sr.subject_id
        stmt_tname = (
            select(User.name)
            .join(SubjectTeacherAssignment, User.id == SubjectTeacherAssignment.teacher_id)
            .where(
                SubjectTeacherAssignment.school_id == school_id,
                SubjectTeacherAssignment.section_id == section_id,
                SubjectTeacherAssignment.offering_id == sub_id,
            )
            .limit(1)
        )
        t_name = await session.scalar(stmt_tname) or "Unassigned"

        stmt_has_marks = select(StudentAssessmentMark.id).where(
            StudentAssessmentMark.school_id == school_id,
            StudentAssessmentMark.section_id == section_id,
            StudentAssessmentMark.offering_id == sub_id,
        )
        if assessment_name and assessment_name != "ALL":
            stmt_has_marks = stmt_has_marks.where(StudentAssessmentMark.term_name == assessment_name)
        has_marks = (await session.execute(stmt_has_marks.limit(1))).scalar_one_or_none() is not None

        if not has_marks:
            subjects_pending_count += 1

        subjects_meta.append({
            "subject_id": sub_id,
            "subject_name": sr.subject_name,
            "subject_code": sr.subject_code,
            "is_core": bool(getattr(sr, "is_core", True)),
            "assigned_teacher_name": t_name,
            "is_marks_entered": has_marks,
        })

    # 4. Enrolled Students
    stmt_enr = (
        select(
            StudentEnrollment.student_id,
            StudentEnrollment.id.label("enrollment_id"),
            StudentEnrollment.roll_number,
            StudentProfile.admission_number,
            StudentProfile.full_name.label("profile_name"),
            User.name.label("user_name"),
        )
        .join(StudentProfile, StudentEnrollment.student_id == StudentProfile.id)
        .outerjoin(User, StudentProfile.user_id == User.id)
        .where(
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.section_id == section_id,
            StudentEnrollment.status == "ACTIVE",
        )
        .order_by(
            StudentEnrollment.roll_number.asc().nulls_last(),
            StudentProfile.admission_number.asc(),
        )
    )
    student_records = (await session.execute(stmt_enr)).fetchall()
    student_ids = [s.student_id for s in student_records]

    # 5. Attendance Percentage per student
    att_pct_map: Dict[str, float] = {}
    if student_ids:
        stmt_att = (
            select(
                StudentAttendanceRecord.student_id,
                func.count(StudentAttendanceRecord.id).label("total_days"),
                func.sum(StudentAttendanceRecord.attendance_credit).label("present_days"),
            )
            .where(
                StudentAttendanceRecord.school_id == school_id,
                StudentAttendanceRecord.section_id == section_id,
                StudentAttendanceRecord.student_id.in_(student_ids),
            )
            .group_by(StudentAttendanceRecord.student_id)
        )
        for att_row in (await session.execute(stmt_att)).fetchall():
            td = att_row.total_days or 0
            pd = float(att_row.present_days or 0.0)
            att_pct_map[att_row.student_id] = round((pd / td) * 100.0, 1) if td > 0 else 100.0

    # 6. Existing Marks Map
    marks_map: Dict[Tuple[str, str], StudentAssessmentMark] = {}
    if student_ids:
        stmt_m = select(StudentAssessmentMark).where(
            StudentAssessmentMark.school_id == school_id,
            StudentAssessmentMark.section_id == section_id,
            StudentAssessmentMark.student_id.in_(student_ids),
        )
        if assessment_name and assessment_name != "ALL":
            stmt_m = stmt_m.where(StudentAssessmentMark.term_name == assessment_name)
        for m_obj in (await session.execute(stmt_m)).scalars().all():
            marks_map[(m_obj.student_id, m_obj.offering_id)] = m_obj

    # 7. Homeroom Remarks Map
    remarks_map: Dict[str, str] = {}
    if student_ids:
        stmt_rmk = select(StudentTermRemark).where(
            StudentTermRemark.school_id == school_id,
            StudentTermRemark.section_id == section_id,
            StudentTermRemark.student_id.in_(student_ids),
        )
        if assessment_name and assessment_name != "ALL":
            stmt_rmk = stmt_rmk.where(StudentTermRemark.term_name == assessment_name)
        for r_obj in (await session.execute(stmt_rmk)).scalars().all():
            remarks_map[r_obj.student_id] = r_obj.remarks

    # 8. Compute Matrix Rows & Grades
    grade_rules = await _get_published_grade_rules(session, school_id)

    students_broadsheet = []
    total_pct_sum = 0.0
    evaluated_students_count = 0
    highest_overall_pct = 0.0
    lowest_overall_pct = 100.0
    pass_cnt = 0
    fail_cnt = 0

    for st in student_records:
        sid = st.student_id
        st_name = st.profile_name or st.user_name or "Student"
        roll = st.roll_number

        scores_by_subject: Dict[str, Any] = {}
        st_obtained_total = 0.0
        st_max_total = 0.0
        has_any_score = False

        for sm in subjects_meta:
            sub_id = sm["subject_id"]
            m_rec = marks_map.get((sid, sub_id))
            if m_rec:
                has_any_score = True
                is_ab = m_rec.grade_letter == "AB"
                obt = 0.0 if is_ab else float(m_rec.marks_obtained)
                mx = float(m_rec.max_marks)
                sub_pct = round((obt / mx) * 100.0, 2) if mx > 0 else 0.0
                g_let = "AB" if is_ab else m_rec.grade_letter
                st_obtained_total += obt
                st_max_total += mx
                scores_by_subject[sub_id] = {
                    "marks_obtained": None if is_ab else obt,
                    "max_marks": mx,
                    "percentage": 0.0 if is_ab else sub_pct,
                    "grade": g_let,
                    "is_absent": is_ab,
                    "is_recorded": True,
                }
            else:
                scores_by_subject[sub_id] = {
                    "marks_obtained": None,
                    "max_marks": 100.0,
                    "percentage": None,
                    "grade": None,
                    "is_absent": False,
                    "is_recorded": False,
                }

        overall_pct = round((st_obtained_total / st_max_total) * 100.0, 2) if st_max_total > 0 else 0.0
        overall_g, _ = _resolve_grade(overall_pct, grade_rules) if has_any_score else ("-", 0.0)
        res_status = "PASS" if overall_pct >= 33.0 else "NEEDS_IMPROVEMENT"

        if has_any_score:
            evaluated_students_count += 1
            total_pct_sum += overall_pct
            if overall_pct > highest_overall_pct:
                highest_overall_pct = overall_pct
            if overall_pct < lowest_overall_pct:
                lowest_overall_pct = overall_pct
            if overall_pct >= 33.0:
                pass_cnt += 1
            else:
                fail_cnt += 1

        students_broadsheet.append({
            "student_id": sid,
            "enrollment_id": st.enrollment_id,
            "roll_number": int(roll) if roll and str(roll).isdigit() else roll,
            "admission_number": st.admission_number,
            "full_name": st_name,
            "attendance_percentage": att_pct_map.get(sid, 100.0),
            "subject_scores": scores_by_subject,
            "total_marks_obtained": round(st_obtained_total, 2),
            "total_max_marks": round(st_max_total, 2),
            "overall_percentage": overall_pct,
            "overall_grade": overall_g,
            "result_status": res_status,
            "section_rank": 1,
            "class_teacher_remarks": remarks_map.get(sid, ""),
        })

    # 9. Standard Competition Ranking (1, 2, 2, 4)
    sorted_by_rank = sorted(
        students_broadsheet,
        key=lambda s: (s["overall_percentage"], s["total_marks_obtained"]),
        reverse=True,
    )

    prev_pct = None
    prev_obtained = None
    prev_rank = 1
    for idx, s_item in enumerate(sorted_by_rank):
        if idx == 0:
            s_item["section_rank"] = 1
            prev_rank = 1
        else:
            if s_item["overall_percentage"] == prev_pct and s_item["total_marks_obtained"] == prev_obtained:
                s_item["section_rank"] = prev_rank
            else:
                s_item["section_rank"] = idx + 1
                prev_rank = idx + 1
        prev_pct = s_item["overall_percentage"]
        prev_obtained = s_item["total_marks_obtained"]

    # Re-order students by roll number for broadsheet ledger viewing
    students_broadsheet.sort(
        key=lambda s: (
            0 if s["roll_number"] is not None else 1,
            s["roll_number"] if isinstance(s["roll_number"], (int, float)) else 9999,
            s["admission_number"],
        )
    )

    # 10. Aggregate Section Summary
    section_avg_pct = round(total_pct_sum / evaluated_students_count, 2) if evaluated_students_count > 0 else 0.0
    pass_pct = round((pass_cnt / evaluated_students_count) * 100.0, 1) if evaluated_students_count > 0 else 0.0
    fin_lowest_pct = lowest_overall_pct if evaluated_students_count > 0 else 0.0

    section_summary = {
        "total_students": len(student_records),
        "evaluated_students_count": evaluated_students_count,
        "section_average_percentage": section_avg_pct,
        "highest_percentage": highest_overall_pct,
        "lowest_percentage": fin_lowest_pct,
        "pass_count": pass_cnt,
        "fail_count": fail_cnt,
        "pass_percentage": pass_pct,
        "subjects_pending_entry_count": subjects_pending_count,
    }

    return {
        "status": "success",
        "data": {
            "section_id": section_id,
            "section_name": sec.name,
            "class_id": sec.class_id,
            "class_name": class_name,
            "assessment_name": assessment_name or "Mid-Term",
            "academic_session": "2026-2027",
            "subjects": subjects_meta,
            "section_summary": section_summary,
            "students": students_broadsheet,
        },
    }


# -----------------------------------------------------------------------------
# MC-T09: Class Teacher Homeroom Remarks Endpoint
# -----------------------------------------------------------------------------
@router.put("/consolidated-broadsheet/remarks")
async def save_homeroom_remarks(
    payload: BroadsheetRemarksPayload,
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Class Teacher saves homeroom conduct & academic remarks for students in their section.
    Strictly verifies Class Teacher authorization.
    """
    school_id = teacher.get("school_id") or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Enforce STRICT Class Teacher Guard
    stmt_check_cta = select(ClassTeacherAssignment.id).where(
        ClassTeacherAssignment.school_id == school_id,
        ClassTeacherAssignment.teacher_id == teacher_id,
        ClassTeacherAssignment.section_id == payload.section_id,
        ClassTeacherAssignment.session_id == session_id,
    ).limit(1)
    cta_obj = await session.scalar(stmt_check_cta)
    if not cta_obj:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the designated Homeroom Class Teacher can update homeroom remarks",
        )

    # 1b. Enforce active enrollment in section
    stmt_enr = select(StudentEnrollment.student_id).where(
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.section_id == payload.section_id,
        StudentEnrollment.academic_year_id == session_id,
        StudentEnrollment.status.in_(["ACTIVE", "ENROLLED"]),
    )
    res_enr = await session.execute(stmt_enr)
    enrolled_student_ids = set(res_enr.scalars().all())

    for r_item in payload.remarks_list:
        if r_item.student_id not in enrolled_student_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Student {r_item.student_id} is not actively enrolled in section {payload.section_id} for this session.",
            )

    saved_count = 0
    for r_item in payload.remarks_list:
        stmt_exist = select(StudentTermRemark).where(
            StudentTermRemark.school_id == school_id,
            StudentTermRemark.session_id == session_id,
            StudentTermRemark.section_id == payload.section_id,
            StudentTermRemark.student_id == r_item.student_id,
            StudentTermRemark.term_name == payload.assessment_name,
        ).limit(1)
        exist_remark = (await session.execute(stmt_exist)).scalar_one_or_none()

        if exist_remark:
            exist_remark.remarks = r_item.remarks
            exist_remark.teacher_id = teacher_id
            exist_remark.updated_at = datetime.utcnow()
        else:
            new_remark = StudentTermRemark(
                school_id=school_id,
                session_id=session_id,
                section_id=payload.section_id,
                student_id=r_item.student_id,
                teacher_id=teacher_id,
                term_name=payload.assessment_name,
                remarks=r_item.remarks,
            )
            session.add(new_remark)
        saved_count += 1

    await session.flush()

    # Audit Logging
    audit = AuditLog(
        id=generate_id("aud"),
        school_id=school_id,
        actor_user_id=teacher_id,
        action="TEACHER_UPDATED_REPORT_REMARKS",
        target_type="student_term_remarks",
        target_id=f"{payload.section_id}:{payload.assessment_name}",
        details=f"Saved remarks for {saved_count} students in section {payload.section_id} for {payload.assessment_name}.",
    )
    session.add(audit)
    await session.flush()

    return {
        "status": "success",
        "message": f"Successfully updated homeroom remarks for {saved_count} students.",
        "data": {
            "section_id": payload.section_id,
            "assessment_name": payload.assessment_name,
            "saved_count": saved_count,
            "recorded_at": datetime.utcnow().isoformat(),
        },
    }
