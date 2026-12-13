from datetime import date
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, func, or_, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.teacher.deps import require_teacher
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id
from app.models.academic import AcademicYear, Class, Section, Subject
from app.models.user import User
from app.models.principal import (
    ClassTeacherAssignment,
    SubjectTeacherAssignment,
    StudentAttendanceRecord,
    StudentAssessmentMark,
)
from app.models.student_lifecycle import (
    StudentProfile,
    StudentEnrollment,
    GuardianProfile,
    GuardianRelationship,
)
from app.services.school_branding import get_school_profile

router = APIRouter(prefix="", tags=["Teacher Portal - Students"])


async def _resolve_active_session_id(session: AsyncSession, school_id: str) -> str:
    stmt = (
        select(AcademicYear.id)
        .where(AcademicYear.school_id == school_id, AcademicYear.status == "ACTIVE")
        .order_by(AcademicYear.created_at.desc())
        .limit(1)
    )
    ay_id = await session.scalar(stmt)
    return ay_id or "ay-2026-2027"


async def _get_teacher_scope(
    session: AsyncSession,
    teacher_id: str,
    school_id: str,
    session_id: str,
) -> Dict[str, Any]:
    """
    Returns authorized section IDs and mappings for the teacher in current session.
    """
    # 1. Homeroom / Class teacher assignment
    stmt_cta = (
        select(ClassTeacherAssignment.section_id)
        .where(
            ClassTeacherAssignment.school_id == school_id,
            ClassTeacherAssignment.teacher_id == teacher_id,
            ClassTeacherAssignment.session_id == session_id,
        )
    )
    cta_res = await session.execute(stmt_cta)
    homeroom_section_ids = set(cta_res.scalars().all())

    # 2. Subject teacher assignments
    stmt_sta = (
        select(SubjectTeacherAssignment.section_id, SubjectTeacherAssignment.offering_id)
        .where(
            SubjectTeacherAssignment.school_id == school_id,
            SubjectTeacherAssignment.teacher_id == teacher_id,
            SubjectTeacherAssignment.session_id == session_id,
        )
    )
    sta_res = await session.execute(stmt_sta)
    subject_sec_map: Dict[str, List[str]] = {}
    for sec_id, off_id in sta_res.fetchall():
        if sec_id not in subject_sec_map:
            subject_sec_map[sec_id] = []
        if off_id and off_id not in subject_sec_map[sec_id]:
            subject_sec_map[sec_id].append(off_id)

    authorized_section_ids = homeroom_section_ids.union(set(subject_sec_map.keys()))

    return {
        "homeroom_section_ids": homeroom_section_ids,
        "subject_sec_map": subject_sec_map,
        "authorized_section_ids": authorized_section_ids,
    }


@router.get("/students/sections")
async def get_teacher_sections(
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    scope = await _get_teacher_scope(session, teacher_id, school_id, session_id)
    authorized_section_ids = scope["authorized_section_ids"]
    homeroom_section_ids = scope["homeroom_section_ids"]
    subject_sec_map = scope["subject_sec_map"]

    if not authorized_section_ids:
        return {"status": "success", "data": []}

    # Query section and class details
    stmt_secs = (
        select(
            Section.id.label("section_id"),
            Section.name.label("section_name"),
            Class.id.label("class_id"),
            Class.name.label("class_name"),
        )
        .join(Class, Section.class_id == Class.id)
        .where(Section.id.in_(authorized_section_ids))
        .order_by(Class.name.asc(), Section.name.asc())
    )
    secs_res = await session.execute(stmt_secs)
    sec_rows = secs_res.fetchall()

    # Pre-fetch subject names
    stmt_subs = select(Subject.id, Subject.name, Subject.code).where(Subject.school_id == school_id)
    subs_res = await session.execute(stmt_subs)
    sub_map = {r.id: (r.name or r.code) for r in subs_res.fetchall()}

    # Pre-fetch student counts per section
    stmt_counts = (
        select(StudentEnrollment.section_id, func.count(StudentEnrollment.id).label("cnt"))
        .where(
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.section_id.in_(authorized_section_ids),
            StudentEnrollment.status == "ACTIVE",
        )
        .group_by(StudentEnrollment.section_id)
    )
    counts_res = await session.execute(stmt_counts)
    counts_map = {r.section_id: (r.cnt or 0) for r in counts_res.fetchall()}

    sections_data = []
    for row in sec_rows:
        sec_id = row.section_id
        is_homeroom = sec_id in homeroom_section_ids
        taught_offering_ids = subject_sec_map.get(sec_id, [])
        subjects_taught = [sub_map.get(oid, oid) for oid in taught_offering_ids]

        if is_homeroom and subjects_taught:
            role_in_section = "BOTH"
        elif is_homeroom:
            role_in_section = "CLASS_TEACHER"
        else:
            role_in_section = "SUBJECT_TEACHER"

        sections_data.append({
            "section_id": sec_id,
            "section_name": row.section_name,
            "class_id": row.class_id,
            "class_name": row.class_name,
            "display_label": f"{row.class_name} - {row.section_name}",
            "student_count": counts_map.get(sec_id, 0),
            "is_class_teacher": is_homeroom,
            "role_in_section": role_in_section,
            "subjects_taught": subjects_taught,
        })

    return {"status": "success", "data": sections_data}


@router.get("/students")
async def get_teacher_students(
    section_id: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    scope = await _get_teacher_scope(session, teacher_id, school_id, session_id)
    authorized_section_ids = scope["authorized_section_ids"]
    homeroom_section_ids = scope["homeroom_section_ids"]

    # Strict Scope Enforcement
    if section_id:
        if section_id not in authorized_section_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not assigned to teach or manage this section",
            )
        target_section_ids = [section_id]
    else:
        target_section_ids = list(authorized_section_ids)

    if not target_section_ids:
        return {"status": "success", "data": [], "total": 0}

    # Query Students enrolled in target sections
    stmt = (
        select(
            StudentProfile.id.label("student_id"),
            StudentProfile.admission_number,
            StudentProfile.full_name.label("profile_full_name"),
            StudentProfile.gender,
            StudentProfile.date_of_birth,
            User.name.label("user_name"),
            User.email.label("user_email"),
            StudentEnrollment.id.label("enrollment_id"),
            StudentEnrollment.roll_number,
            Class.id.label("class_id"),
            Class.name.label("class_name"),
            Section.id.label("section_id"),
            Section.name.label("section_name"),
            GuardianProfile.display_name.label("guardian_name"),
            GuardianProfile.relationship_contact_phone.label("guardian_phone"),
            GuardianRelationship.relationship_type.label("guardian_relation"),
        )
        .join(User, StudentProfile.user_id == User.id)
        .join(
            StudentEnrollment,
            (StudentEnrollment.student_id == StudentProfile.id)
            & (StudentEnrollment.academic_year_id == session_id)
            & (StudentEnrollment.status == "ACTIVE"),
        )
        .join(Class, StudentEnrollment.class_id == Class.id)
        .join(Section, StudentEnrollment.section_id == Section.id)
        .outerjoin(
            GuardianRelationship,
            (GuardianRelationship.student_id == StudentProfile.id)
            & (GuardianRelationship.is_primary_contact == True),
        )
        .outerjoin(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
        .where(
            StudentProfile.school_id == school_id,
            StudentEnrollment.section_id.in_(target_section_ids),
        )
    )

    if search:
        search_filter = f"%{search}%"
        stmt = stmt.where(
            or_(
                StudentProfile.full_name.ilike(search_filter),
                User.name.ilike(search_filter),
                StudentProfile.admission_number.ilike(search_filter),
                StudentEnrollment.roll_number.ilike(search_filter),
            )
        )

    # Order by section name, then roll number (with numerical cast safety or fallback to admission_number)
    stmt = stmt.order_by(
        Section.name.asc(),
        StudentEnrollment.roll_number.asc().nulls_last(),
        StudentProfile.admission_number.asc(),
    )
    rows = (await session.execute(stmt)).fetchall()

    if not rows:
        return {"status": "success", "data": [], "total": 0}

    student_ids = [r.student_id for r in rows]

    # Pre-aggregate attendance per student
    att_map: Dict[str, Dict[str, Any]] = {}
    att_stmt = (
        select(
            StudentAttendanceRecord.student_id,
            func.count(StudentAttendanceRecord.id).label("total_days"),
            func.sum(StudentAttendanceRecord.attendance_credit).label("present_days"),
        )
        .where(
            StudentAttendanceRecord.school_id == school_id,
            StudentAttendanceRecord.student_id.in_(student_ids),
            or_(
                StudentAttendanceRecord.session_id == session_id,
                StudentAttendanceRecord.academic_year_id == session_id,
            ),
        )
        .group_by(StudentAttendanceRecord.student_id)
    )
    att_rows = (await session.execute(att_stmt)).fetchall()
    for ar in att_rows:
        tot = ar.total_days or 0
        pres = float(ar.present_days or 0.0)
        pct = round((pres / tot) * 100.0, 1) if tot > 0 else 0.0
        att_map[ar.student_id] = {
            "total_days": tot,
            "present_days": pres,
            "percentage": pct,
            "is_chronic_absentee": pct < 75.0 if tot > 0 else False,
        }

    # Pre-aggregate assessment exam averages per student
    perf_map: Dict[str, float] = {}
    perf_stmt = (
        select(
            StudentAssessmentMark.student_id,
            func.avg((StudentAssessmentMark.marks_obtained / StudentAssessmentMark.max_marks) * 100.0).label("avg_pct"),
        )
        .where(
            StudentAssessmentMark.school_id == school_id,
            StudentAssessmentMark.student_id.in_(student_ids),
            StudentAssessmentMark.session_id == session_id,
        )
        .group_by(StudentAssessmentMark.student_id)
    )
    perf_rows = (await session.execute(perf_stmt)).fetchall()
    for pr in perf_rows:
        perf_map[pr.student_id] = round(float(pr.avg_pct), 1) if pr.avg_pct is not None else 0.0

    students = []
    for r in rows:
        name = r.profile_full_name or r.user_name or "Student"
        att_info = att_map.get(r.student_id, {"percentage": 100.0, "is_chronic_absentee": False})
        exam_avg = perf_map.get(r.student_id, 0.0)

        students.append({
            "student_id": r.student_id,
            "enrollment_id": r.enrollment_id,
            "admission_number": r.admission_number,
            "roll_number": r.roll_number or "-",
            "full_name": name,
            "gender": r.gender or "N/A",
            "date_of_birth": r.date_of_birth.isoformat() if r.date_of_birth else None,
            "class_id": r.class_id,
            "class_name": r.class_name,
            "section_id": r.section_id,
            "section_name": r.section_name,
            "is_homeroom": r.section_id in homeroom_section_ids,
            "guardian_name": r.guardian_name or "-",
            "guardian_phone": r.guardian_phone or "-",
            "guardian_relation": r.guardian_relation or "Guardian",
            "attendance_percentage": att_info["percentage"],
            "is_chronic_absentee": att_info["is_chronic_absentee"],
            "exam_average": exam_avg,
        })

    return {"status": "success", "data": students, "total": len(students)}


@router.get("/students/{student_id}/report-card")
async def get_teacher_student_report_card(
    student_id: str,
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    scope = await _get_teacher_scope(session, teacher_id, school_id, session_id)
    authorized_section_ids = scope["authorized_section_ids"]
    subject_sec_map = scope["subject_sec_map"]

    # 1. Fetch student core details & active enrollment
    stmt = (
        select(
            StudentProfile.id.label("student_id"),
            StudentProfile.admission_number,
            StudentProfile.full_name.label("profile_full_name"),
            StudentProfile.gender,
            StudentProfile.date_of_birth,
            StudentProfile.primary_contact_number,
            StudentProfile.student_email,
            User.name.label("user_name"),
            User.email.label("user_email"),
            StudentEnrollment.roll_number,
            Class.id.label("class_id"),
            Class.name.label("class_name"),
            Section.id.label("section_id"),
            Section.name.label("section_name"),
            GuardianProfile.display_name.label("guardian_name"),
            GuardianProfile.relationship_contact_phone.label("guardian_phone"),
            GuardianProfile.relationship_contact_email.label("guardian_email"),
            GuardianRelationship.relationship_type.label("guardian_relation"),
        )
        .join(User, StudentProfile.user_id == User.id)
        .join(
            StudentEnrollment,
            (StudentEnrollment.student_id == StudentProfile.id)
            & (StudentEnrollment.academic_year_id == session_id)
            & (StudentEnrollment.status == "ACTIVE"),
        )
        .join(Class, StudentEnrollment.class_id == Class.id)
        .join(Section, StudentEnrollment.section_id == Section.id)
        .outerjoin(
            GuardianRelationship,
            (GuardianRelationship.student_id == StudentProfile.id)
            & (GuardianRelationship.is_primary_contact == True),
        )
        .outerjoin(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
        .where(
            StudentProfile.id == student_id,
            StudentProfile.school_id == school_id,
        )
    )
    row = (await session.execute(stmt)).first()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found or not active in the current session.",
        )

    # Strict Scope Enforcement: Student must be in one of the teacher's authorized sections
    if row.section_id not in authorized_section_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not teach or manage this student",
        )

    # 2. Pre-fetch subject name mapping
    stmt_subs = select(Subject.id, Subject.name, Subject.code).where(Subject.school_id == school_id)
    subs_res = await session.execute(stmt_subs)
    sub_map = {r.id: {"name": r.name or r.code, "code": r.code} for r in subs_res.fetchall()}

    # Subjects taught by this teacher in the student's section
    teacher_offerings_in_section = set(subject_sec_map.get(row.section_id, []))

    # 3. Attendance Summary
    att_stmt = (
        select(StudentAttendanceRecord)
        .where(
            StudentAttendanceRecord.student_id == student_id,
            StudentAttendanceRecord.school_id == school_id,
            or_(
                StudentAttendanceRecord.session_id == session_id,
                StudentAttendanceRecord.academic_year_id == session_id,
            ),
        )
        .order_by(StudentAttendanceRecord.date.desc())
    )
    att_records = (await session.execute(att_stmt)).scalars().all()

    total_days = len(att_records)
    present_days = sum(float(a.attendance_credit or 0.0) for a in att_records if a.status == "PRESENT")
    absent_days = sum(1 for a in att_records if a.status == "ABSENT")
    late_days = sum(1 for a in att_records if a.status == "LATE")
    attendance_pct = round((present_days / total_days) * 100.0, 1) if total_days > 0 else 0.0

    recent_attendance = [
        {
            "id": a.id,
            "date": str(a.date or a.attendance_date or a.created_at.date()),
            "status": a.status,
            "attendance_credit": float(a.attendance_credit or 0.0),
            "remarks": a.remarks or "",
        }
        for a in att_records[:15]
    ]

    # 4. Assessment Marks
    sam_stmt = (
        select(StudentAssessmentMark)
        .where(
            StudentAssessmentMark.student_id == student_id,
            StudentAssessmentMark.school_id == school_id,
            StudentAssessmentMark.session_id == session_id,
        )
        .order_by(StudentAssessmentMark.term_name.asc(), StudentAssessmentMark.offering_id.asc())
    )
    sam_records = (await session.execute(sam_stmt)).scalars().all()

    marks_list = []
    total_obtained = 0.0
    total_max = 0.0

    for m in sam_records:
        sub_info = sub_map.get(m.offering_id, {"name": m.offering_id, "code": m.offering_id})
        obtained = float(m.marks_obtained or 0.0)
        max_m = float(m.max_marks or 100.0)
        pct = round((obtained / max_m) * 100.0, 1) if max_m > 0 else 0.0
        total_obtained += obtained
        total_max += max_m

        marks_list.append({
            "mark_id": m.id,
            "offering_id": m.offering_id,
            "subject_name": sub_info["name"],
            "subject_code": sub_info["code"],
            "term_name": m.term_name,
            "marks_obtained": obtained,
            "max_marks": max_m,
            "percentage": pct,
            "grade_letter": m.grade_letter or "-",
            "is_passing": pct >= 40.0,
            "is_taught_by_me": m.offering_id in teacher_offerings_in_section,
        })

    overall_exam_pct = round((total_obtained / total_max) * 100.0, 1) if total_max > 0 else 0.0
    school_profile = await get_school_profile(session, school_id)

    return {
        "status": "success",
        "school_profile": school_profile,
        "data": {
            "school_profile": school_profile,
            "student": {
                "student_id": row.student_id,
                "admission_number": row.admission_number,
                "full_name": row.profile_full_name or row.user_name or "Student",
                "roll_number": row.roll_number or "-",
                "gender": row.gender or "N/A",
                "date_of_birth": row.date_of_birth.isoformat() if row.date_of_birth else None,
                "class_id": row.class_id,
                "class_name": row.class_name,
                "section_id": row.section_id,
                "section_name": row.section_name,
                "student_email": row.student_email or row.user_email or "-",
                "guardian_name": row.guardian_name or "-",
                "guardian_phone": row.guardian_phone or "-",
                "guardian_email": row.guardian_email or "-",
                "guardian_relation": row.guardian_relation or "Guardian",
            },
            "attendance": {
                "overall_percentage": attendance_pct,
                "total_days": total_days,
                "present_days": present_days,
                "absent_days": absent_days,
                "late_days": late_days,
                "is_chronic_absentee": attendance_pct < 75.0 if total_days > 0 else False,
                "recent_records": recent_attendance,
            },
            "academics": {
                "overall_percentage": overall_exam_pct,
                "total_marks_obtained": total_obtained,
                "total_max_marks": total_max,
                "records": marks_list,
            },
        },
    }
