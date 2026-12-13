import asyncio
import os
import sys
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

# Add backend directory to sys.path
backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from fastapi import HTTPException
from app.api.v1.student.routes import (
    submit_student_homework,
    HomeworkSubmissionPayload,
)
from app.models.portal_extensions import Homework, HomeworkStatus, HomeworkSubmission, SubmissionStatus
from app.models.student_lifecycle import StudentProfile, StudentEnrollment

async def run_tests():
    print("Testing Medium Issue 19: portals:student-legacy-homework-submit-bypass...")

    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    mock_session.commit = AsyncMock()

    user = {"user_id": "usr_s1", "school_id": "sch-alpha", "role": "student"}

    sp = MagicMock(spec=StudentProfile)
    sp.id = "sp_1"
    sp.user_id = "usr_s1"
    sp.school_id = "sch-alpha"

    enr = MagicMock(spec=StudentEnrollment)
    enr.student_id = "sp_1"
    enr.section_id = "sec_10A"
    enr.status = "ACTIVE"

    # Test 1: Reject DRAFT homework
    hw_draft = MagicMock(spec=Homework)
    hw_draft.id = "hw_1"
    hw_draft.school_id = "sch-alpha"
    hw_draft.section_id = "sec_10A"
    hw_draft.status = HomeworkStatus.DRAFT

    # Return (sp, enr) for first query, hw_draft for second query
    res_sp = MagicMock()
    res_sp.first.return_value = (sp, enr)

    res_hw = MagicMock()
    res_hw.scalar_one_or_none.return_value = hw_draft

    mock_session.execute.side_effect = [res_sp, res_hw]

    payload = HomeworkSubmissionPayload(homework_id="hw_1", content="My answer")

    try:
        await submit_student_homework(payload, user, mock_session)
        assert False, "Should have raised 400 for DRAFT homework"
    except HTTPException as e:
        assert e.status_code == 400
        assert "draft homework" in e.detail.lower()
        print("Test 1 Passed: DRAFT homework submission rejected with 400.")

    # Test 2: Reject cross-section submission
    hw_diff_sec = MagicMock(spec=Homework)
    hw_diff_sec.id = "hw_2"
    hw_diff_sec.school_id = "sch-alpha"
    hw_diff_sec.section_id = "sec_10B"  # Different section!
    hw_diff_sec.status = HomeworkStatus.PUBLISHED

    res_hw.scalar_one_or_none.return_value = hw_diff_sec
    mock_session.execute.side_effect = [res_sp, res_hw]

    payload = HomeworkSubmissionPayload(homework_id="hw_2", content="My answer")

    try:
        await submit_student_homework(payload, user, mock_session)
        assert False, "Should have raised 403 for section mismatch"
    except HTTPException as e:
        assert e.status_code == 403
        assert "not enrolled in the section" in e.detail.lower()
        print("Test 2 Passed: Cross-section homework submission rejected with 403.")

    # Test 3: Reject overwriting already GRADED submission
    hw_valid = MagicMock(spec=Homework)
    hw_valid.id = "hw_3"
    hw_valid.school_id = "sch-alpha"
    hw_valid.section_id = "sec_10A"
    hw_valid.status = HomeworkStatus.PUBLISHED

    res_hw.scalar_one_or_none.return_value = hw_valid

    sub_graded = MagicMock(spec=HomeworkSubmission)
    sub_graded.id = "sub_1"
    sub_graded.status = SubmissionStatus.GRADED

    res_sub = MagicMock()
    res_sub.scalar_one_or_none.return_value = sub_graded

    mock_session.execute.side_effect = [res_sp, res_hw, res_sub]

    payload = HomeworkSubmissionPayload(homework_id="hw_3", content="New answer")

    try:
        await submit_student_homework(payload, user, mock_session)
        assert False, "Should have raised 409 for already GRADED submission"
    except HTTPException as e:
        assert e.status_code == 409
        assert "already been graded" in e.detail.lower()
        print("Test 3 Passed: Overwriting GRADED submission rejected with 409.")

    # Test 4: Reject cross-tenant attachment URL
    res_sub.scalar_one_or_none.return_value = None
    mock_session.execute.side_effect = [res_sp, res_hw, res_sub]

    payload = HomeworkSubmissionPayload(
        homework_id="hw_3",
        content="Answer",
        attachment_url="tenants/sch-evil/ay-2026/homework/sol.pdf"
    )

    try:
        await submit_student_homework(payload, user, mock_session)
        assert False, "Should have raised 403 for cross-tenant attachment"
    except HTTPException as e:
        assert e.status_code == 403
        assert "cross-tenant" in e.detail.lower() or "forbidden" in e.detail.lower()
        print("Test 4 Passed: Cross-tenant attachment URL rejected with 403.")

    # Test 5: Valid submission succeeds
    mock_session.execute.side_effect = [res_sp, res_hw, res_sub]
    payload = HomeworkSubmissionPayload(
        homework_id="hw_3",
        content="Valid answer",
        attachment_url="tenants/sch-alpha/ay-2026/homework/my_work.pdf"
    )

    res = await submit_student_homework(payload, user, mock_session)
    assert res["status"] == "success"
    print("Test 5 Passed: Valid homework submission accepted successfully.")

    print("\nALL Medium 19 tests passed successfully!")

if __name__ == "__main__":
    asyncio.run(run_tests())
