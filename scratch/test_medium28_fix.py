import asyncio
import os
import sys
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

# Add backend directory to sys.path
backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from fastapi import HTTPException
from app.services.teacher_handover import TeacherHandoverService
from app.models.teacher_lifecycle import (
    TeacherEmployment,
    TeacherHandoverCase,
    TeacherHandoverItem,
    SchoolMembership,
    EmploymentStatus,
    HandoverStatus,
    HandoverResolutionStatus,
)
from app.models.principal import ClassTeacherAssignment, SubjectTeacherAssignment, TimetableSlot
from app.models.academic import Class, Section, Subject
from app.models.user import User
from app.schemas.teacher_enrollment import (
    TeacherHandoverInitiateRequest,
    TeacherHandoverItemResolveRequest,
    TeacherHandoverCompleteRequest,
)

async def run_tests():
    print("Testing Medium Issue 28: teacher-handover-lifecycle-bypass-and-stale-assignments...")

    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    mock_session.flush = AsyncMock()

    # Test 1: initiate_handover rejects ARCHIVED employment
    emp_archived = MagicMock(spec=TeacherEmployment)
    emp_archived.id = "emp_1"
    emp_archived.school_id = "sch-alpha"
    emp_archived.employment_status = "ARCHIVED"

    mock_session.scalar.return_value = emp_archived
    init_req = TeacherHandoverInitiateRequest(effective_date=date.today(), reason="Resignation")

    try:
        await TeacherHandoverService.initiate_handover(mock_session, "sch-alpha", "emp_1", init_req, "usr_admin")
        assert False, "Should have rejected handover for ARCHIVED employment"
    except HTTPException as e:
        assert e.status_code == 400
        assert "already archived" in e.detail.lower()
        print("Test 1 Passed: Handover initiation for ARCHIVED employment rejected with 400.")

    # Test 2: resolve_item requires valid active replacement_membership_id on REASSIGNED
    item = MagicMock(spec=TeacherHandoverItem)
    item.id = "item_1"
    item.handover_case_id = "case_1"
    item.school_id = "sch-alpha"
    item.dependency_type = "CLASS_TEACHER"
    item.source_record_id = "cta_1"
    item.title = "Class Teacher Allocation"
    item.description = "Homeroom responsibility"
    item.resolution_status = "PENDING"
    item.replacement_membership_id = None
    item.resolution_note = None
    item.resolved_by_user_id = None
    item.resolved_at = None

    mock_session.scalar.return_value = item

    # 2A: Missing replacement_membership_id
    resolve_req_missing = TeacherHandoverItemResolveRequest(
        resolution_status=HandoverResolutionStatus.REASSIGNED,
        replacement_membership_id=None,
    )
    try:
        await TeacherHandoverService.resolve_item(mock_session, "sch-alpha", "case_1", "item_1", resolve_req_missing, "usr_admin")
        assert False, "Should have rejected missing replacement membership"
    except HTTPException as e:
        assert e.status_code == 400
        assert "replacement membership id is required" in e.detail.lower()
        print("Test 2A Passed: Missing replacement_membership_id rejected with 400.")

    # 2B: Inactive replacement membership
    rep_mem_inactive = MagicMock(spec=SchoolMembership)
    rep_mem_inactive.school_id = "sch-alpha"
    rep_mem_inactive.status = "SUSPENDED"

    mock_session.get.return_value = rep_mem_inactive
    resolve_req = TeacherHandoverItemResolveRequest(
        resolution_status=HandoverResolutionStatus.REASSIGNED,
        replacement_membership_id="mem_inactive",
    )
    try:
        await TeacherHandoverService.resolve_item(mock_session, "sch-alpha", "case_1", "item_1", resolve_req, "usr_admin")
        assert False, "Should have rejected inactive replacement membership"
    except HTTPException as e:
        assert e.status_code == 400
        assert "not active" in e.detail.lower()
        print("Test 2B Passed: Inactive replacement membership rejected with 400.")

    # 2C: Valid active replacement teacher succeeds and updates allocation
    rep_mem_active = MagicMock(spec=SchoolMembership)
    rep_mem_active.school_id = "sch-alpha"
    rep_mem_active.status = "ACTIVE"
    rep_mem_active.user_id = "usr_new_teacher"

    cta_obj = MagicMock(spec=ClassTeacherAssignment)
    cta_obj.teacher_id = "usr_old_teacher"

    mock_session.get.side_effect = [rep_mem_active, cta_obj]

    with patch("app.services.teacher_handover.record_audit_log", AsyncMock()):
        await TeacherHandoverService.resolve_item(mock_session, "sch-alpha", "case_1", "item_1", resolve_req, "usr_admin")
        assert cta_obj.teacher_id == "usr_new_teacher", "ClassTeacherAssignment should be reassigned to new teacher"
        print("Test 2C Passed: Allocation successfully reassigned to active replacement teacher.")

    # Test 3: complete_handover deactivates User and SchoolMembership and increments credential_version
    case_obj = MagicMock(spec=TeacherHandoverCase)
    case_obj.id = "case_1"
    case_obj.school_id = "sch-alpha"
    case_obj.teacher_employment_id = "emp_2"
    case_obj.initiated_by_user_id = "usr_admin"
    case_obj.effective_date = date.today()
    case_obj.handover_status = "COMPLETED"
    case_obj.reason = "Finished handover"
    case_obj.completed_at = None

    emp_active = MagicMock(spec=TeacherEmployment)
    emp_active.id = "emp_2"
    emp_active.user_id = "usr_leaving_teacher"
    emp_active.row_version = 1

    user_obj = MagicMock(spec=User)
    user_obj.is_active = True
    user_obj.account_status = "ACTIVE"
    user_obj.credential_version = 1

    membership_obj = MagicMock(spec=SchoolMembership)
    membership_obj.status = "ACTIVE"

    mock_session.scalar.side_effect = [case_obj, 0]  # pending_cnt = 0
    mock_session.get.side_effect = [emp_active, user_obj]

    mock_mems_res = MagicMock()
    mock_mems_res.scalars.return_value.all.return_value = [membership_obj]
    mock_items_res = MagicMock()
    mock_items_res.scalars.return_value.all.return_value = []
    mock_session.execute.side_effect = [mock_mems_res, mock_items_res]

    complete_req = TeacherHandoverCompleteRequest(reason="Finished handover")

    with patch("app.services.teacher_handover.record_audit_log", AsyncMock()):
        await TeacherHandoverService.complete_handover(mock_session, "sch-alpha", "case_1", complete_req, "usr_admin")
        assert emp_active.employment_status == "ARCHIVED"
        assert user_obj.is_active is False, "User should be deactivated"
        assert user_obj.account_status == "SUSPENDED"
        assert user_obj.credential_version == 2, "credential_version should be incremented to revoke sessions"
        assert membership_obj.status == "ARCHIVED", "SchoolMembership should be ARCHIVED"
        print("Test 3 Passed: complete_handover deactivates User & Membership and increments credential_version.")

    print("\nALL Medium 28 tests passed successfully!")

if __name__ == "__main__":
    asyncio.run(run_tests())
