from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import distinct, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.principal.deps import require_principal
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id
from app.models.academic import AcademicYear, Class, Section
from app.models.principal import (
    ClassTeacherAssignment,
    StudentAssessmentMark,
    StudentAttendanceRecord,
    SubjectTeacherAssignment,
    TimetableSlot,
)
from app.models.student_lifecycle import (
    GuardianProfile,
    GuardianRelationship,
    StudentEnrollment,
    StudentProfile,
)
from app.models.teacher_lifecycle import TeacherEmployment
from app.models.user import User
from app.services.school_branding import get_school_profile

router = APIRouter(prefix="/directory", tags=["Principal Directory"])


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


@router.get("/students")
async def get_students_directory(
    request: Request,
    class_id: Optional[str] = Query(None),
    section_id: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    session_id = await _resolve_active_session_id(session, school_id)

    # Base query for students enrolled in current session
    stmt = (
        select(
            StudentProfile.id.label("student_id"),
            StudentProfile.admission_number,
            StudentProfile.lifecycle_status,
            StudentProfile.full_name.label("profile_full_name"),
            User.name.label("user_name"),
            User.email.label("user_email"),
            StudentEnrollment.roll_number,
            Class.id.label("class_id"),
            Class.name.label("class_name"),
            Section.id.label("section_id"),
            Section.name.label("section_name"),
            GuardianProfile.display_name.label("guardian_name"),
            GuardianProfile.relationship_contact_phone.label("guardian_phone"),
        )
        .join(User, StudentProfile.user_id == User.id)
        .outerjoin(
            StudentEnrollment,
            (StudentEnrollment.student_id == StudentProfile.id)
            & (StudentEnrollment.academic_year_id == session_id)
            & (StudentEnrollment.status == "ACTIVE"),
        )
        .outerjoin(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
        .outerjoin(
            GuardianRelationship,
            (GuardianRelationship.student_id == StudentProfile.id)
            & (GuardianRelationship.is_primary_contact == True),
        )
        .outerjoin(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
        .where(
            StudentProfile.school_id == school_id,
            StudentProfile.is_graduated == False,
        )
    )

    if class_id:
        stmt = stmt.where(StudentEnrollment.class_id == class_id)
    if section_id:
        stmt = stmt.where(StudentEnrollment.section_id == section_id)
    if search:
        search_filter = f"%{search}%"
        stmt = stmt.where(
            or_(
                User.name.ilike(search_filter),
                StudentProfile.admission_number.ilike(search_filter),
                User.email.ilike(search_filter),
                StudentProfile.full_name.ilike(search_filter),
            )
        )

    # Count total
    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await session.scalar(count_stmt)) or 0

    # Paginate and order
    stmt = stmt.order_by(StudentProfile.admission_number.asc()).limit(limit).offset(offset)
    rows = (await session.execute(stmt)).fetchall()

    student_ids = [r.student_id for r in rows]

    # Pre-aggregate attendance per student
    att_map: Dict[str, float] = {}
    if student_ids:
        att_query = (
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
        for att_r in (await session.execute(att_query)).fetchall():
            tot = att_r.total_days or 0
            pres = float(att_r.present_days or 0.0)
            att_map[att_r.student_id] = round((pres / tot) * 100.0, 1) if tot > 0 else 0.0

    # Pre-aggregate performance average per student
    perf_map: Dict[str, float] = {}
    if student_ids:
        perf_query = (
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
        for perf_r in (await session.execute(perf_query)).fetchall():
            perf_map[perf_r.student_id] = round(float(perf_r.avg_pct), 1) if perf_r.avg_pct is not None else 0.0

    results = []
    for r in rows:
        name = r.profile_full_name or r.user_name or "Unknown Student"
        results.append({
            "id": r.student_id,
            "admission_number": r.admission_number,
            "name": name,
            "email": r.user_email or "",
            "class_id": r.class_id,
            "class_name": r.class_name or "Unassigned",
            "section_id": r.section_id,
            "section_name": r.section_name or "-",
            "roll_number": r.roll_number or "-",
            "guardian_name": r.guardian_name or "-",
            "guardian_phone": r.guardian_phone or "-",
            "status": r.lifecycle_status or "ACTIVE",
            "attendance_pct": att_map.get(r.student_id, 0.0),
            "average_marks_pct": perf_map.get(r.student_id, 0.0),
        })

    return {
        "status": "ok",
        "academic_session_id": session_id,
        "total": total,
        "students": results,
    }


@router.get("/teachers")
async def get_teachers_directory(
    request: Request,
    employment_status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    session_id = await _resolve_active_session_id(session, school_id)

    stmt = (
        select(
            TeacherEmployment.id.label("employment_id"),
            TeacherEmployment.employee_code,
            TeacherEmployment.designation,
            TeacherEmployment.department,
            TeacherEmployment.employment_status,
            User.id.label("user_id"),
            User.name.label("teacher_name"),
            User.email.label("teacher_email"),
        )
        .join(User, TeacherEmployment.user_id == User.id)
        .where(TeacherEmployment.school_id == school_id)
    )

    if employment_status:
        stmt = stmt.where(TeacherEmployment.employment_status == employment_status)
    if search:
        search_filter = f"%{search}%"
        stmt = stmt.where(
            or_(
                User.name.ilike(search_filter),
                TeacherEmployment.employee_code.ilike(search_filter),
                User.email.ilike(search_filter),
                TeacherEmployment.department.ilike(search_filter),
                TeacherEmployment.designation.ilike(search_filter),
            )
        )

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await session.scalar(count_stmt)) or 0

    stmt = stmt.order_by(TeacherEmployment.employee_code.asc()).limit(limit).offset(offset)
    rows = (await session.execute(stmt)).fetchall()

    teacher_user_ids = [r.user_id for r in rows]

    # Map class teacher allocations
    ct_map: Dict[str, Dict[str, str]] = {}
    if teacher_user_ids:
        ct_query = (
            select(
                ClassTeacherAssignment.teacher_id,
                Section.id.label("section_id"),
                Section.name.label("section_name"),
                Class.name.label("class_name"),
            )
            .join(Section, ClassTeacherAssignment.section_id == Section.id)
            .join(Class, Section.class_id == Class.id)
            .where(
                ClassTeacherAssignment.school_id == school_id,
                ClassTeacherAssignment.session_id == session_id,
                ClassTeacherAssignment.teacher_id.in_(teacher_user_ids),
            )
        )
        for ct_r in (await session.execute(ct_query)).fetchall():
            ct_map[ct_r.teacher_id] = {
                "section_id": ct_r.section_id,
                "label": f"{ct_r.class_name} - {ct_r.section_name}",
            }

    # Map assigned subjects count
    subjects_count_map: Dict[str, int] = {}
    if teacher_user_ids:
        sub_query = (
            select(
                SubjectTeacherAssignment.teacher_id,
                func.count(distinct(SubjectTeacherAssignment.offering_id)).label("cnt"),
            )
            .where(
                SubjectTeacherAssignment.school_id == school_id,
                SubjectTeacherAssignment.session_id == session_id,
                SubjectTeacherAssignment.teacher_id.in_(teacher_user_ids),
            )
            .group_by(SubjectTeacherAssignment.teacher_id)
        )
        for sub_r in (await session.execute(sub_query)).fetchall():
            subjects_count_map[sub_r.teacher_id] = sub_r.cnt or 0

    # Map timetable periods weekly load
    periods_load_map: Dict[str, int] = {}
    if teacher_user_ids:
        tt_query = (
            select(
                TimetableSlot.teacher_id,
                func.count(TimetableSlot.id).label("slots_cnt"),
            )
            .where(
                TimetableSlot.school_id == school_id,
                TimetableSlot.session_id == session_id,
                TimetableSlot.teacher_id.in_(teacher_user_ids),
            )
            .group_by(TimetableSlot.teacher_id)
        )
        for tt_r in (await session.execute(tt_query)).fetchall():
            periods_load_map[tt_r.teacher_id] = tt_r.slots_cnt or 0

    results = []
    for r in rows:
        ct_info = ct_map.get(r.user_id)
        results.append({
            "id": r.employment_id,
            "user_id": r.user_id,
            "employee_code": r.employee_code,
            "name": r.teacher_name or "Faculty Member",
            "email": r.teacher_email or "",
            "designation": r.designation or "Teacher",
            "department": r.department or "Academics",
            "employment_status": r.employment_status,
            "assigned_class_teacher_section": ct_info["label"] if ct_info else None,
            "assigned_class_teacher_section_id": ct_info["section_id"] if ct_info else None,
            "assigned_subjects_count": subjects_count_map.get(r.user_id, 0),
            "weekly_periods_load": periods_load_map.get(r.user_id, 0),
        })

    return {
        "status": "ok",
        "academic_session_id": session_id,
        "total": total,
        "teachers": results,
    }


@router.get("/classes-sections")
async def get_classes_sections_list(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"

    stmt = (
        select(
            Class.id.label("class_id"),
            Class.name.label("class_name"),
            Class.order_index,
            Section.id.label("section_id"),
            Section.name.label("section_name"),
        )
        .join(Section, Section.class_id == Class.id)
        .where(
            Class.school_id == school_id,
            Class.is_active == True,
            Section.is_active == True,
        )
        .order_by(Class.order_index.asc(), Section.name.asc())
    )
    rows = (await session.execute(stmt)).fetchall()

    classes_map: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        if r.class_id not in classes_map:
            classes_map[r.class_id] = {
                "id": r.class_id,
                "name": r.class_name,
                "order_index": r.order_index,
                "sections": [],
            }
        classes_map[r.class_id]["sections"].append({
            "id": r.section_id,
            "name": r.section_name,
        })

    return {
        "status": "ok",
        "classes": list(classes_map.values()),
    }


@router.get("/students/{student_id}/report-card")
async def get_student_report_card(
    student_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Fetch student core details
    stmt = (
        select(
            StudentProfile.id.label("student_id"),
            StudentProfile.admission_number,
            StudentProfile.lifecycle_status,
            StudentProfile.full_name.label("profile_full_name"),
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
        )
        .join(User, StudentProfile.user_id == User.id)
        .outerjoin(
            StudentEnrollment,
            (StudentEnrollment.student_id == StudentProfile.id)
            & (StudentEnrollment.academic_year_id == session_id)
            & (StudentEnrollment.status == "ACTIVE"),
        )
        .outerjoin(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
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
            detail=f"Student {student_id} not found.",
        )

    # 2. Fetch subject names lookup
    subj_rows = (await session.execute(text("SELECT id, name, code FROM subjects"))).fetchall()
    subj_name_map = {sr.id: sr.name for sr in subj_rows}

    # 3. Attendance records & statistics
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
        for a in att_records[:20]
    ]

    # 4. Examination Assessment Marks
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
        sub_name = subj_name_map.get(m.offering_id)
        if not sub_name:
            # Fallback formatting e.g. sub-c9-math -> Mathematics
            raw = m.offering_id.replace("sub-c9-", "").replace("sub-", "").replace("-", " ")
            sub_name = raw.title()

        obt = float(m.marks_obtained)
        mx = float(m.max_marks)
        pct = round((obt / mx) * 100.0, 1) if mx > 0 else 0.0
        total_obtained += obt
        total_max += mx

        marks_list.append({
            "id": m.id,
            "offering_id": m.offering_id,
            "subject_name": sub_name,
            "term_name": m.term_name,
            "marks_obtained": obt,
            "max_marks": mx,
            "percentage": pct,
            "grade_letter": m.grade_letter or "-",
            "grade_point": float(m.grade_point) if m.grade_point is not None else None,
        })

    overall_avg_pct = round((total_obtained / total_max) * 100.0, 1) if total_max > 0 else 0.0

    # Overall grade resolution
    if overall_avg_pct >= 90:
        overall_grade = "A+"
    elif overall_avg_pct >= 80:
        overall_grade = "A"
    elif overall_avg_pct >= 70:
        overall_grade = "B"
    elif overall_avg_pct >= 60:
        overall_grade = "C"
    elif overall_avg_pct >= 50:
        overall_grade = "D"
    else:
        overall_grade = "F"

    st_name = row.profile_full_name or row.user_name or "Student"
    school_profile = await get_school_profile(session, school_id)

    return {
        "status": "ok",
        "school_profile": school_profile,
        "academic_session_id": session_id,
        "student": {
            "id": row.student_id,
            "admission_number": row.admission_number,
            "name": st_name,
            "email": row.student_email or row.user_email or "",
            "phone": row.primary_contact_number or "-",
            "class_id": row.class_id,
            "class_name": row.class_name or "Unassigned",
            "section_id": row.section_id,
            "section_name": row.section_name or "-",
            "roll_number": row.roll_number or "-",
            "guardian_name": row.guardian_name or "-",
            "guardian_phone": row.guardian_phone or "-",
            "guardian_email": row.guardian_email or "-",
            "status": row.lifecycle_status or "ACTIVE",
        },
        "attendance": {
            "overall_percentage": attendance_pct,
            "total_days": total_days,
            "present_days": present_days,
            "absent_days": absent_days,
            "late_days": late_days,
            "is_chronic_absentee": attendance_pct < 75.0,
            "recent_records": recent_attendance,
        },
        "report_card": {
            "overall_average_pct": overall_avg_pct,
            "overall_grade": overall_grade,
            "total_subjects": len(marks_list),
            "marks": marks_list,
        },
    }
