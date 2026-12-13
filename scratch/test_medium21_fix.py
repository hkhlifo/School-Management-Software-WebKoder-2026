import asyncio
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

# Add backend directory to sys.path
backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from fastapi import HTTPException
from app.api.v1.teacher.marks import (
    _verify_subject_teacher_guard,
    get_teacher_marks_metadata,
    get_consolidated_section_broadsheet,
    save_homeroom_remarks,
    BroadsheetRemarksPayload,
    StudentRemarkItem,
)
from app.models.principal import SubjectTeacherAssignment, ClassTeacherAssignment
from app.models.student_lifecycle import StudentEnrollment
from app.models.audit import AuditLog

async def run_tests():
    print("Testing Medium Issue 21: portals:teacher-marks-missing-session-scope-and-remarks-enrollment-check...")

    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    mock_session.flush = AsyncMock()

    teacher = {"user_id": "tch_1", "school_id": "sch-alpha", "role": "teacher"}

    # -------------------------------------------------------------
    # Test 1: _verify_subject_teacher_guard checks session_id
    # -------------------------------------------------------------
    mock_res = MagicMock()
    mock_res.scalar_one_or_none.return_value = None  # No STA in current session!
    mock_session.execute.return_value = mock_res

    try:
        await _verify_subject_teacher_guard(
            session=mock_session,
            teacher_id="tch_1",
            school_id="sch-alpha",
            section_id="sec_10A",
            subject_id="sub_math",
            session_id="ay_2026",
        )
        assert False, "Should have raised 403 for unassigned session"
    except HTTPException as e:
        assert e.status_code == 403
        assert "not assigned to teach this subject" in e.detail.lower()
        print("Test 1A Passed: Unassigned session subject teacher rejected with 403.")

    # Valid session passes
    mock_res.scalar_one_or_none.return_value = "sta_1"
    res = await _verify_subject_teacher_guard(
        session=mock_session,
        teacher_id="tch_1",
        school_id="sch-alpha",
        section_id="sec_10A",
        subject_id="sub_math",
        session_id="ay_2026",
    )
    assert res is True
    print("Test 1B Passed: Matching active session subject teacher authorized.")

    # -------------------------------------------------------------
    # Test 2: get_consolidated_section_broadsheet requires CTA for session
    # -------------------------------------------------------------
    mock_session.scalar.return_value = None  # No CTA for this session
    with patch("app.api.v1.teacher.marks._resolve_active_session_id", AsyncMock(return_value="ay_2026")):
        try:
            await get_consolidated_section_broadsheet(
                section_id="sec_10A",
                assessment_name="Mid-Term",
                session=mock_session,
                teacher=teacher,
            )
            assert False, "Should have raised 403 when CTA not in active session"
        except HTTPException as e:
            assert e.status_code == 403
            assert "designated homeroom class teacher" in e.detail.lower()
            print("Test 2 Passed: Broadsheet rejects teacher without CTA in active session.")

    # -------------------------------------------------------------
    # Test 3: save_homeroom_remarks requires active enrollment
    # -------------------------------------------------------------
    remarks_payload = BroadsheetRemarksPayload(
        section_id="sec_10A",
        assessment_name="Mid-Term",
        remarks_list=[
            StudentRemarkItem(student_id="st_unenrolled", remarks="Needs improvement")
        ]
    )

    mock_session.scalar.return_value = "cta_1"  # Teacher is CTA for session
    mock_enr_res = MagicMock()
    mock_enr_res.scalars.return_value.all.return_value = ["st_1", "st_2"]  # st_unenrolled not enrolled!
    mock_session.execute.return_value = mock_enr_res

    with patch("app.api.v1.teacher.marks._resolve_active_session_id", AsyncMock(return_value="ay_2026")):
        try:
            await save_homeroom_remarks(
                payload=remarks_payload,
                session=mock_session,
                teacher=teacher,
            )
            assert False, "Should have rejected remarks for non-enrolled student"
        except HTTPException as e:
            assert e.status_code == 400
            assert "not actively enrolled" in e.detail.lower()
            print("Test 3A Passed: Remarks for non-enrolled student rejected with 400.")

    # Valid enrolled student succeeds and emits AuditLog
    valid_remarks_payload = BroadsheetRemarksPayload(
        section_id="sec_10A",
        assessment_name="Mid-Term",
        remarks_list=[
            StudentRemarkItem(student_id="st_1", remarks="Excellent progress")
        ]
    )
    mock_exist_res = MagicMock()
    mock_exist_res.scalar_one_or_none.return_value = None  # New remark
    mock_session.execute.side_effect = [mock_enr_res, mock_exist_res]

    with patch("app.api.v1.teacher.marks._resolve_active_session_id", AsyncMock(return_value="ay_2026")):
        res = await save_homeroom_remarks(
            payload=valid_remarks_payload,
            session=mock_session,
            teacher=teacher,
        )
        assert res["status"] == "success"
        added_objs = [call.args[0] for call in mock_session.add.call_args_list]
        audit_logs = [obj for obj in added_objs if isinstance(obj, AuditLog)]
        assert len(audit_logs) > 0, "AuditLog should be emitted"
        assert audit_logs[0].school_id == "sch-alpha"
        assert audit_logs[0].action == "TEACHER_UPDATED_REPORT_REMARKS"
        print("Test 3B Passed: Valid homeroom remarks succeed with tenant-scoped AuditLog.")

    print("\nALL Medium 21 tests passed successfully!")

if __name__ == "__main__":
    asyncio.run(run_tests())
