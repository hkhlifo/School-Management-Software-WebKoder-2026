import asyncio
import os
import sys
from datetime import date, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

# Add backend directory to sys.path
backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from fastapi import HTTPException
from app.api.v1.teacher.routes import (
    save_bulk_attendance,
    save_bulk_marks,
    create_homework,
    BulkAttendancePayload,
    AttendanceEntry,
    BulkMarksPayload,
    MarkEntry,
    CreateHomeworkPayload,
)
from app.models.academic import AcademicYear
from app.models.principal import SubjectTeacherAssignment, AttendanceSession
from app.models.audit import AuditLog

async def run_tests():
    print("Testing Medium Issue 20: portals:teacher-bulk-marks-and-attendance-authorization-bypass...")

    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    mock_session.flush = AsyncMock()

    user = {"user_id": "tch_1", "school_id": "sch-alpha", "role": "teacher"}

    # -------------------------------------------------------------
    # 1. Bulk Attendance Tests
    # -------------------------------------------------------------
    # Test 1A: Future date rejected
    future_date = (date.today() + timedelta(days=2)).isoformat()
    att_payload_future = BulkAttendancePayload(
        section_id="sec_10A",
        attendance_date=future_date,
        records=[AttendanceEntry(student_id="st_1", status="PRESENT")]
    )

    with patch("app.api.v1.teacher.routes.verify_homeroom_attendance_access", AsyncMock(return_value=True)), \
         patch("app.api.v1.teacher.routes.resolve_active_academic_year", AsyncMock(return_value=MagicMock(id="ay_1"))):
        try:
            await save_bulk_attendance(att_payload_future, user, mock_session)
            assert False, "Should have rejected future attendance date"
        except HTTPException as e:
            assert e.status_code == 400
            assert "future date" in e.detail.lower()
            print("Test 1A Passed: Future attendance date rejected with 400.")

    # Test 1B: Non-enrolled student rejected
    today_str = date.today().isoformat()
    att_payload_unenrolled = BulkAttendancePayload(
        section_id="sec_10A",
        attendance_date=today_str,
        records=[AttendanceEntry(student_id="st_intruder", status="PRESENT")]
    )

    # Return empty enrollments
    mock_enr_res = MagicMock()
    mock_enr_res.scalars.return_value.all.return_value = ["st_1", "st_2"]  # only st_1 and st_2 enrolled
    mock_session.execute.return_value = mock_enr_res

    with patch("app.api.v1.teacher.routes.verify_homeroom_attendance_access", AsyncMock(return_value=True)), \
         patch("app.api.v1.teacher.routes.resolve_active_academic_year", AsyncMock(return_value=MagicMock(id="ay_1"))):
        try:
            await save_bulk_attendance(att_payload_unenrolled, user, mock_session)
            assert False, "Should have rejected non-enrolled student"
        except HTTPException as e:
            assert e.status_code == 400
            assert "not actively enrolled" in e.detail.lower()
            print("Test 1B Passed: Non-enrolled student attendance rejected with 400.")

    # -------------------------------------------------------------
    # 2. Bulk Marks Tests
    # -------------------------------------------------------------
    marks_payload = BulkMarksPayload(
        section_id="sec_10A",
        offering_id="sub_math",
        term_name="Term 1",
        records=[MarkEntry(student_id="st_1", marks_obtained=95.0, max_marks=100.0)]
    )

    # Test 2A: Unassigned Subject Teacher rejected with 403
    mock_sta_res = MagicMock()
    mock_sta_res.scalar_one_or_none.return_value = None  # No STA record!
    mock_session.execute.return_value = mock_sta_res

    with patch("app.api.v1.teacher.routes.verify_teacher_class_access", AsyncMock(return_value=True)), \
         patch("app.api.v1.teacher.routes.resolve_active_academic_year", AsyncMock(return_value=MagicMock(id="ay_1"))):
        try:
            await save_bulk_marks(marks_payload, user, mock_session)
            assert False, "Should have rejected marks for unassigned subject teacher"
        except HTTPException as e:
            assert e.status_code == 403
            assert "SubjectTeacherAssignment" in e.detail
            print("Test 2A Passed: Unassigned Subject Teacher marks rejected with 403.")

    # Test 2B: Invalid bounds (marks > max_marks) rejected with 400
    marks_payload_invalid = BulkMarksPayload(
        section_id="sec_10A",
        offering_id="sub_math",
        term_name="Term 1",
        records=[MarkEntry(student_id="st_1", marks_obtained=105.0, max_marks=100.0)]
    )
    mock_sta_res.scalar_one_or_none.return_value = "sta_1"  # STA exists
    mock_enr_res.scalars.return_value.all.return_value = ["st_1"]

    mock_session.execute.side_effect = [mock_sta_res, mock_enr_res]

    with patch("app.api.v1.teacher.routes.verify_teacher_class_access", AsyncMock(return_value=True)), \
         patch("app.api.v1.teacher.routes.resolve_active_academic_year", AsyncMock(return_value=MagicMock(id="ay_1"))):
        try:
            await save_bulk_marks(marks_payload_invalid, user, mock_session)
            assert False, "Should have rejected marks > max_marks"
        except HTTPException as e:
            assert e.status_code == 400
            assert "between 0 and max marks" in e.detail.lower()
            print("Test 2B Passed: Marks exceeding max_marks rejected with 400.")

    # -------------------------------------------------------------
    # 3. Create Homework Tests
    # -------------------------------------------------------------
    hw_payload = CreateHomeworkPayload(
        section_id="sec_10A",
        offering_id="sub_math",
        title="Math HW 1",
        description="Problems 1-10",
        due_date=date.today() + timedelta(days=5),
        max_marks=10.0
    )

    # Test 3A: Unassigned Subject Teacher rejected with 403
    mock_sta_res.scalar_one_or_none.return_value = None  # No STA record!
    mock_session.execute.side_effect = None
    mock_session.execute.return_value = mock_sta_res

    with patch("app.api.v1.teacher.routes.verify_teacher_class_access", AsyncMock(return_value=True)), \
         patch("app.api.v1.teacher.routes.resolve_active_academic_year", AsyncMock(return_value=MagicMock(id="ay_1"))):
        try:
            await create_homework(hw_payload, user, mock_session)
            assert False, "Should have rejected homework creation for unassigned teacher"
        except HTTPException as e:
            assert e.status_code == 403
            assert "SubjectTeacherAssignment" in e.detail
            print("Test 3A Passed: Homework creation by unassigned teacher rejected with 403.")

    # Test 3B: Valid homework creation succeeds and writes AuditLog
    mock_sta_res.scalar_one_or_none.return_value = "sta_1"
    mock_session.execute.return_value = mock_sta_res

    with patch("app.api.v1.teacher.routes.verify_teacher_class_access", AsyncMock(return_value=True)), \
         patch("app.api.v1.teacher.routes.resolve_active_academic_year", AsyncMock(return_value=MagicMock(id="ay_1"))):
        res = await create_homework(hw_payload, user, mock_session)
        assert res["status"] == "success"
        # Check audit log added
        added_objs = [call.args[0] for call in mock_session.add.call_args_list]
        audit_logs = [obj for obj in added_objs if isinstance(obj, AuditLog)]
        assert len(audit_logs) > 0, "AuditLog should have been emitted"
        assert audit_logs[0].action == "TEACHER_CREATED_HOMEWORK"
        print("Test 3B Passed: Valid homework creation succeeds with AuditLog emission.")

    print("\nALL Medium 20 tests passed successfully!")

if __name__ == "__main__":
    asyncio.run(run_tests())
