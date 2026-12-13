from datetime import date, datetime, timedelta, timezone
import math
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.student.deps import require_student
from app.db.session import get_db_session
from app.models.academic import (
    AcademicTerm,
    AcademicYear,
    Class,
    ClassSubject,
    GradeScale,
    GradeScaleRule,
    GradeScaleVersion,
    Section,
    Subject,
)
from app.models.principal import (
    ClassTeacherAssignment,
    StudentAssessmentMark,
    StudentAttendanceRecord,
    StudentTermRemark,
    SubjectTeacherAssignment,
)
from app.models.school import School
from app.services.school_branding import get_school_profile
from app.models.student_lifecycle import (
    GuardianProfile,
    GuardianRelationship,
    StudentEnrollment,
    StudentProfile,
)
from app.models.user import User

router = APIRouter(prefix="/results", tags=["Student Exam Results & Report Card"])


async def _resolve_student_enrollment_context(
    session: AsyncSession,
    user_id: str,
    requested_session_id: Optional[str] = None,
):
    stmt_sp = select(StudentProfile).where(StudentProfile.user_id == user_id).limit(1)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if not sp:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    query = (
        select(StudentEnrollment, AcademicYear, Class, Section)
        .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
        .where(
            StudentEnrollment.student_id == sp.id,
            StudentEnrollment.status == "ACTIVE",
        )
    )

    if requested_session_id:
        query = query.where(StudentEnrollment.academic_year_id == requested_session_id)
    else:
        query = query.order_by(AcademicYear.start_date.desc())

    enr_row = (await session.execute(query.limit(1))).first()
    if not enr_row:
        # Fallback to current_academic_year_id if set
        if sp.current_academic_year_id and not requested_session_id:
            query_fb = (
                select(StudentEnrollment, AcademicYear, Class, Section)
                .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
                .join(Class, StudentEnrollment.class_id == Class.id)
                .outerjoin(Section, StudentEnrollment.section_id == Section.id)
                .where(
                    StudentEnrollment.student_id == sp.id,
                    StudentEnrollment.academic_year_id == sp.current_academic_year_id,
                )
                .limit(1)
            )
            enr_row = (await session.execute(query_fb)).first()

    return sp, enr_row


async def _get_published_grade_scale(
    session: AsyncSession, school_id: str
) -> Tuple[Optional[GradeScale], List[GradeScaleRule]]:
    stmt = (
        select(GradeScale, GradeScaleRule)
        .join(GradeScaleVersion, GradeScale.id == GradeScaleVersion.grade_scale_id)
        .join(GradeScaleRule, GradeScaleVersion.id == GradeScaleRule.grade_scale_version_id)
        .where(
            GradeScale.school_id == school_id,
            or_(
                GradeScaleVersion.status == "PUBLISHED",
                text("grade_scale_versions.status::text = 'PUBLISHED'"),
            ),
        )
        .order_by(GradeScaleRule.sort_order.asc(), GradeScaleRule.mark_from.desc())
    )
    rows = (await session.execute(stmt)).all()
    if rows:
        scale = rows[0][0]
        rules = [r[1] for r in rows]
        return scale, rules

    # Fallback to any version scoped strictly to this school
    stmt_any = (
        select(GradeScale, GradeScaleRule)
        .join(GradeScaleVersion, GradeScale.id == GradeScaleVersion.grade_scale_id)
        .join(GradeScaleRule, GradeScaleVersion.id == GradeScaleRule.grade_scale_version_id)
        .where(GradeScale.school_id == school_id)
        .order_by(GradeScaleRule.sort_order.asc(), GradeScaleRule.mark_from.desc())
    )
    rows_any = (await session.execute(stmt_any)).all()
    if rows_any:
        return rows_any[0][0], [r[1] for r in rows_any]

    return None, []


def _resolve_letter_grade(percentage: float, rules: List[GradeScaleRule]) -> Tuple[str, float]:
    if rules:
        sorted_rules = sorted(rules, key=lambda x: float(x.mark_from), reverse=True)
        for r in sorted_rules:
            min_m = float(r.mark_from)
            max_m = float(r.mark_to)
            if min_m <= percentage <= max_m or (min_m <= math.floor(percentage * 100) / 100 <= max_m):
                return r.grade_label, float(r.grade_point) if r.grade_point is not None else 0.0

    # Standard Fallback Scale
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


@router.get("/overview")
async def get_student_results_overview(
    term_id: Optional[str] = Query(None, description="Optional term ID or name"),
    session_id: Optional[str] = Query(None, description="Optional historical session ID"),
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    """
    MC-S09: Resolves examination results, section averages, competition rank (1, 2, 2, 4),
    and homeroom teacher remarks for the authenticated student.
    """
    user_id = caller["user_id"]
    school_id = caller.get("school_id") or "sch-main"

    sp, enr_row = await _resolve_student_enrollment_context(session, user_id, session_id)
    if not enr_row:
        return {
            "session_id": "",
            "session_name": "",
            "term_id": None,
            "term_name": "No Active Term",
            "available_terms": [],
            "grade_scale": {"scale_id": None, "scale_name": None, "bands": []},
            "overall_summary": {
                "total_inherited_subjects": 0,
                "evaluated_subjects_count": 0,
                "is_evaluation_complete": False,
                "total_marks_obtained": 0.0,
                "total_max_marks": 0.0,
                "overall_percentage": 0.0,
                "overall_grade": None,
                "pass_status": "IN_PROGRESS",
                "section_rank": None,
                "total_students_in_section": 0,
                "section_average_percentage": 0.0,
                "delta_from_section_average": 0.0,
                "homeroom_remarks": {
                    "remarks_text": None,
                    "class_teacher_name": None,
                    "updated_at": None,
                },
            },
            "subject_results": [],
        }

    enr, ay, cls_obj, sec_obj = enr_row
    sec_id = sec_obj.id if sec_obj else None
    cls_id = cls_obj.id

    # 1. Resolve Available Terms
    stmt_terms = (
        select(AcademicTerm)
        .where(
            AcademicTerm.school_id == school_id,
            AcademicTerm.academic_year_id == ay.id,
        )
        .order_by(AcademicTerm.start_date.asc())
    )
    terms_list = (await session.execute(stmt_terms)).scalars().all()

    # Also check distinct term_names recorded in student_assessment_marks for this section
    stmt_distinct_terms = select(StudentAssessmentMark.term_name).where(
        StudentAssessmentMark.school_id == school_id,
        StudentAssessmentMark.section_id == sec_id,
        StudentAssessmentMark.session_id == ay.id,
    ).distinct()
    distinct_term_names = (await session.execute(stmt_distinct_terms)).scalars().all()

    available_terms: List[Dict[str, Any]] = []
    seen_term_names = set()

    for t in terms_list:
        seen_term_names.add(t.name)
        available_terms.append({
            "term_id": t.id,
            "term_name": t.name,
            "is_active": str(t.status).upper() == "ACTIVE",
        })

    for d_name in distinct_term_names:
        if d_name and d_name not in seen_term_names:
            seen_term_names.add(d_name)
            available_terms.append({
                "term_id": d_name.lower().replace(" ", "-"),
                "term_name": d_name,
                "is_active": False,
            })

    if not available_terms:
        available_terms = [{
            "term_id": "term-1",
            "term_name": "Term 1",
            "is_active": True,
        }]

    # 2. Pick Target Term
    target_term_name = None
    target_term_id = None

    if term_id:
        # Match by ID or Name
        matched = next((t for t in available_terms if t["term_id"] == term_id or t["term_name"] == term_id), None)
        if matched:
            target_term_name = matched["term_name"]
            target_term_id = matched["term_id"]
        else:
            target_term_name = term_id
            target_term_id = term_id
    else:
        # Pick active term, or term with marks, or first
        active_t = next((t for t in available_terms if t["is_active"]), None)
        if active_t:
            target_term_name = active_t["term_name"]
            target_term_id = active_t["term_id"]
        else:
            target_term_name = available_terms[0]["term_name"]
            target_term_id = available_terms[0]["term_id"]

    # 3. Grade Scale & Rules
    scale_obj, rules = await _get_published_grade_scale(session, school_id)
    grade_scale_bands = [
        {
            "grade": r.grade_label,
            "min_percentage": float(r.mark_from),
            "max_percentage": float(r.mark_to),
            "grade_point": float(r.grade_point) if r.grade_point is not None else None,
            "description": getattr(r, "remark", None) or getattr(r, "description", None),
        }
        for r in rules
    ]

    # 4. Class-Inherited Subjects (PP-07)
    stmt_subs = (
        select(Subject, ClassSubject.is_core)
        .join(ClassSubject, Subject.id == ClassSubject.subject_id)
        .where(
            ClassSubject.class_id == cls_id,
            Subject.is_active == True,
        )
        .order_by(ClassSubject.is_core.desc(), Subject.name.asc())
    )
    subj_rows = (await session.execute(stmt_subs)).all()

    # Mapped Subject Teachers (PP-05) for this section
    sta_map: Dict[str, str] = {}
    if sec_id:
        stmt_sta = (
            select(SubjectTeacherAssignment.offering_id, User.name)
            .join(User, SubjectTeacherAssignment.teacher_id == User.id)
            .where(
                SubjectTeacherAssignment.section_id == sec_id,
            )
        )
        for sub_id, t_name in (await session.execute(stmt_sta)).all():
            sta_map[sub_id] = t_name

    # 5. Class Teacher for homeroom remarks
    class_teacher_name = None
    if sec_id:
        stmt_cta = (
            select(User.name)
            .join(ClassTeacherAssignment, ClassTeacherAssignment.teacher_id == User.id)
            .where(
                ClassTeacherAssignment.section_id == sec_id,
            )
            .limit(1)
        )
        class_teacher_name = await session.scalar(stmt_cta)

    # 6. Homeroom Remarks from MC-T09
    stmt_rmk = select(StudentTermRemark).where(
        StudentTermRemark.student_id == sp.id,
        StudentTermRemark.section_id == sec_id,
        StudentTermRemark.term_name == target_term_name,
    ).limit(1)
    rmk_obj = (await session.execute(stmt_rmk)).scalar_one_or_none()
    homeroom_remarks_data = {
        "remarks_text": rmk_obj.remarks if rmk_obj else None,
        "class_teacher_name": class_teacher_name,
        "updated_at": rmk_obj.updated_at.isoformat() if rmk_obj and rmk_obj.updated_at else None,
    }

    # 7. Query All Marks in this Section & Term for Competition Ranking & Section Averages
    stmt_all_marks = select(StudentAssessmentMark).where(
        StudentAssessmentMark.section_id == sec_id,
        StudentAssessmentMark.term_name == target_term_name,
    )
    all_sec_marks = (await session.execute(stmt_all_marks)).scalars().all()

    # Query all active students in section
    stmt_sec_students = select(StudentEnrollment.student_id).where(
        StudentEnrollment.section_id == sec_id,
        StudentEnrollment.academic_year_id == ay.id,
        StudentEnrollment.status == "ACTIVE",
    )
    sec_student_ids = list((await session.execute(stmt_sec_students)).scalars().all())
    total_students_in_section = len(sec_student_ids) if sec_student_ids else 1

    # Map marks by (student_id, offering_id)
    sec_marks_map: Dict[Tuple[str, str], StudentAssessmentMark] = {}
    for m in all_sec_marks:
        sec_marks_map[(m.student_id, m.offering_id)] = m

    # Calculate per-subject section stats
    subject_marks_grouped: Dict[str, List[float]] = {}
    for m in all_sec_marks:
        if m.grade_letter != "AB" and float(m.max_marks or 0) > 0:
            pct = round((float(m.marks_obtained) / float(m.max_marks)) * 100.0, 2)
            subject_marks_grouped.setdefault(m.offering_id, []).append(pct)

    # Calculate student totals for standard competition ranking (1, 2, 2, 4)
    student_scores: List[Dict[str, Any]] = []
    for s_id in sec_student_ids:
        st_obt = 0.0
        st_mx = 0.0
        has_marks = False
        for s_obj, _ in subj_rows:
            m_rec = sec_marks_map.get((s_id, s_obj.id))
            if m_rec:
                has_marks = True
                if m_rec.grade_letter != "AB":
                    st_obt += float(m_rec.marks_obtained)
                st_mx += float(m_rec.max_marks)

        st_pct = round((st_obt / st_mx) * 100.0, 2) if st_mx > 0 else 0.0
        if has_marks:
            student_scores.append({
                "student_id": s_id,
                "obtained": round(st_obt, 2),
                "max": round(st_mx, 2),
                "percentage": st_pct,
            })

    # Competition ranking (1, 2, 2, 4)
    sorted_scores = sorted(
        student_scores,
        key=lambda s: (s["percentage"], s["obtained"]),
        reverse=True,
    )
    rank_map: Dict[str, int] = {}
    prev_pct = None
    prev_obtained = None
    prev_rank = 1
    for idx, item in enumerate(sorted_scores):
        if idx == 0:
            rank_map[item["student_id"]] = 1
            prev_rank = 1
        else:
            if item["percentage"] == prev_pct and item["obtained"] == prev_obtained:
                rank_map[item["student_id"]] = prev_rank
            else:
                rank_map[item["student_id"]] = idx + 1
                prev_rank = idx + 1
        prev_pct = item["percentage"]
        prev_obtained = item["obtained"]

    current_student_rank = rank_map.get(sp.id)

    # Section-wide average percentage
    if student_scores:
        section_average_percentage = round(
            sum(s["percentage"] for s in student_scores) / len(student_scores), 1
        )
    else:
        section_average_percentage = 0.0

    # 8. Build Authenticated Student's Subject Results
    total_inherited_subjects = len(subj_rows)
    evaluated_subjects_count = 0
    total_marks_obtained = 0.0
    total_max_marks = 0.0

    subject_results: List[Dict[str, Any]] = []

    for s_obj, _ in subj_rows:
        sub_id = s_obj.id
        my_mark = sec_marks_map.get((sp.id, sub_id))

        sub_all_pcts = subject_marks_grouped.get(sub_id, [])
        sec_sub_avg = round(sum(sub_all_pcts) / len(sub_all_pcts), 1) if sub_all_pcts else None
        sec_sub_highest = round(max(sub_all_pcts), 1) if sub_all_pcts else None

        if my_mark:
            evaluated_subjects_count += 1
            is_ab = my_mark.grade_letter == "AB"
            obt = 0.0 if is_ab else float(my_mark.marks_obtained)
            mx = float(my_mark.max_marks)
            pct = round((obt / mx) * 100.0, 1) if mx > 0 and not is_ab else 0.0

            total_marks_obtained += obt
            total_max_marks += mx

            grade_letter = "AB" if is_ab else (my_mark.grade_letter or _resolve_letter_grade(pct, rules)[0])
            pass_status = "FAIL" if (pct < 33.0 or is_ab) else "PASS"
            delta_sub = round(pct - sec_sub_avg, 1) if sec_sub_avg is not None and not is_ab else None

            subject_results.append({
                "subject_id": sub_id,
                "subject_name": s_obj.name,
                "subject_code": s_obj.code,
                "teacher_name": sta_map.get(sub_id),
                "is_graded": True,
                "marks_obtained": obt,
                "max_marks": mx,
                "percentage": pct,
                "grade": grade_letter,
                "pass_status": pass_status,
                "section_subject_average_percentage": sec_sub_avg,
                "section_subject_highest_percentage": sec_sub_highest,
                "delta_from_subject_average": delta_sub,
                "remarks": None,
            })
        else:
            subject_results.append({
                "subject_id": sub_id,
                "subject_name": s_obj.name,
                "subject_code": s_obj.code,
                "teacher_name": sta_map.get(sub_id),
                "is_graded": False,
                "marks_obtained": None,
                "max_marks": None,
                "percentage": None,
                "grade": None,
                "pass_status": "PENDING",
                "section_subject_average_percentage": sec_sub_avg,
                "section_subject_highest_percentage": sec_sub_highest,
                "delta_from_subject_average": None,
                "remarks": None,
            })

    # Overall Metrics & Safe Math
    is_evaluation_complete = (
        evaluated_subjects_count == total_inherited_subjects and total_inherited_subjects > 0
    )
    overall_percentage = (
        round((total_marks_obtained / total_max_marks) * 100.0, 1) if total_max_marks > 0 else 0.0
    )
    overall_grade = (
        _resolve_letter_grade(overall_percentage, rules)[0] if evaluated_subjects_count > 0 else None
    )

    if is_evaluation_complete:
        overall_pass_status = "PASS" if overall_percentage >= 33.0 else "FAIL"
    else:
        overall_pass_status = "IN_PROGRESS"

    delta_from_sec_avg = (
        round(overall_percentage - section_average_percentage, 1) if evaluated_subjects_count > 0 else 0.0
    )

    return {
        "session_id": ay.id,
        "session_name": ay.name,
        "term_id": target_term_id,
        "term_name": target_term_name,
        "available_terms": available_terms,
        "grade_scale": {
            "scale_id": scale_obj.id if scale_obj else None,
            "scale_name": scale_obj.name if scale_obj else None,
            "bands": grade_scale_bands,
        },
        "overall_summary": {
            "total_inherited_subjects": total_inherited_subjects,
            "evaluated_subjects_count": evaluated_subjects_count,
            "is_evaluation_complete": is_evaluation_complete,
            "total_marks_obtained": round(total_marks_obtained, 2),
            "total_max_marks": round(total_max_marks, 2),
            "overall_percentage": overall_percentage,
            "overall_grade": overall_grade,
            "pass_status": overall_pass_status,
            "section_rank": current_student_rank,
            "total_students_in_section": total_students_in_section,
            "section_average_percentage": section_average_percentage,
            "delta_from_section_average": delta_from_sec_avg,
            "homeroom_remarks": homeroom_remarks_data,
        },
        "subject_results": subject_results,
    }


@router.get("/report-card")
async def get_student_printable_report_card(
    term_id: Optional[str] = Query(None, description="Optional term ID or name"),
    session_id: Optional[str] = Query(None, description="Optional historical session ID"),
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    """
    MC-S10: Generates the official printable executive report card for the authenticated student.
    Enforces strict self-only access and exact mathematical parity with PP-03 and MC-T03.
    """
    user_id = caller["user_id"]
    school_id = caller.get("school_id") or "sch-main"

    # 1. School Information
    school_profile = await get_school_profile(session, school_id)
    school_info = {
        "school_id": school_profile["school_id"],
        "school_name": school_profile["name"],
        "school_code": school_profile["school_code"],
        "affiliation_board": school_profile["affiliation_board"],
        "affiliation_number": school_profile["affiliation_number"],
        "udise_code": school_profile["udise_code"],
        "address_line": school_profile["address_line"],
        "city": school_profile["city"],
        "state": school_profile["state"],
        "pincode": school_profile["pincode"],
        "contact_phone": school_profile["contact_phone"],
        "logo_url": school_profile["logo_url"],
    }

    # 2. Student Enrollment & Guardian
    stmt = (
        select(
            StudentProfile.id.label("student_id"),
            StudentProfile.admission_number,
            StudentProfile.full_name.label("profile_full_name"),
            StudentProfile.gender,
            StudentProfile.date_of_birth,
            User.name.label("user_name"),
            StudentEnrollment.roll_number,
            Class.id.label("class_id"),
            Class.name.label("class_name"),
            Section.id.label("section_id"),
            Section.name.label("section_name"),
            AcademicYear.id.label("session_id"),
            AcademicYear.name.label("session_name"),
            GuardianProfile.display_name.label("guardian_name"),
        )
        .join(User, StudentProfile.user_id == User.id)
        .join(
            StudentEnrollment,
            (StudentEnrollment.student_id == StudentProfile.id)
            & (StudentEnrollment.status == "ACTIVE"),
        )
        .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .join(Section, StudentEnrollment.section_id == Section.id)
        .outerjoin(
            GuardianRelationship,
            (GuardianRelationship.student_id == StudentProfile.id)
            & (GuardianRelationship.is_primary_contact == True),
        )
        .outerjoin(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
        .where(
            StudentProfile.user_id == user_id,
        )
    )

    if session_id:
        stmt = stmt.where(StudentEnrollment.academic_year_id == session_id)
    else:
        stmt = stmt.order_by(AcademicYear.start_date.desc())

    row = (await session.execute(stmt.limit(1))).first()
    if not row:
        raise HTTPException(status_code=404, detail="Student profile or active enrollment not found.")

    # 3. Class Teacher Allocation
    stmt_cta = (
        select(User.name)
        .join(ClassTeacherAssignment, ClassTeacherAssignment.teacher_id == User.id)
        .where(
            ClassTeacherAssignment.section_id == row.section_id,
        )
        .limit(1)
    )
    class_teacher_name = await session.scalar(stmt_cta)

    # 4. Attendance Summary
    att_stmt = (
        select(StudentAttendanceRecord)
        .where(
            StudentAttendanceRecord.student_id == row.student_id,
            or_(
                StudentAttendanceRecord.session_id == row.session_id,
                StudentAttendanceRecord.academic_year_id == row.session_id,
            ),
        )
    )
    att_records = (await session.execute(att_stmt)).scalars().all()
    total_sessions = len(att_records)
    present_count = sum(1 for a in att_records if (a.status or "").upper() == "PRESENT")
    att_percentage = round((present_count / total_sessions) * 100.0, 1) if total_sessions > 0 else 100.0
    is_chronic_absentee = (total_sessions > 0 and att_percentage < 75.0)

    # 5. Reuse Exam Overview Logic for Academic Scores
    overview_data = await get_student_results_overview(
        term_id=term_id,
        session_id=row.session_id,
        caller=caller,
        session=session,
    )

    overview_summary = overview_data["overall_summary"]
    overview_subjects = overview_data["subject_results"]

    report_card_subjects = [
        {
            "subject_name": s["subject_name"],
            "subject_code": s["subject_code"],
            "marks_obtained": s["marks_obtained"],
            "max_marks": s["max_marks"],
            "percentage": s["percentage"],
            "grade": s["grade"],
            "pass_status": s["pass_status"],
        }
        for s in overview_subjects
    ]

    return {
        "status": "success",
        "school_profile": school_profile,
        "data": {
            "school_profile": school_profile,
            "school": school_info,
            "student": {
                "student_id": row.student_id,
                "admission_number": row.admission_number,
                "full_name": row.profile_full_name or row.user_name or "Student",
                "roll_number": row.roll_number,
                "gender": row.gender,
                "date_of_birth": row.date_of_birth.isoformat() if row.date_of_birth else None,
                "class_name": row.class_name,
                "section_name": row.section_name,
                "session_name": row.session_name,
                "primary_guardian_name": row.guardian_name,
                "class_teacher_name": class_teacher_name,
            },
            "term": {
                "term_name": overview_data["term_name"],
            },
            "attendance": {
                "total_sessions": total_sessions,
                "present_count": present_count,
                "attendance_percentage": att_percentage,
                "is_chronic_absentee": is_chronic_absentee,
            },
            "academics": {
                "total_marks_obtained": overview_summary["total_marks_obtained"],
                "total_max_marks": overview_summary["total_max_marks"],
                "overall_percentage": overview_summary["overall_percentage"],
                "overall_grade": overview_summary["overall_grade"],
                "section_rank": overview_summary["section_rank"],
                "total_students_in_section": overview_summary["total_students_in_section"],
                "result_status": overview_summary["pass_status"],
                "homeroom_remarks": overview_summary["homeroom_remarks"]["remarks_text"],
                "subjects": report_card_subjects,
            },
            "generated_at_iso": datetime.now(timezone.utc).isoformat(),
        },
    }
