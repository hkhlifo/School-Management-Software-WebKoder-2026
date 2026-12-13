import asyncio
import sys
import os
sys.path.insert(0, os.path.abspath('backend'))

from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from fastapi import HTTPException

# Test TeacherEnrollmentService.create_employment
from app.services.teacher_enrollment import TeacherEnrollmentService
from app.schemas.teacher_enrollment import TeacherEnrollmentCreate
from app.models.user import User, UserType
from app.models.teacher_lifecycle import SchoolMembership


async def test_super_admin_email_rejected():
    session = AsyncMock()
    session.get.return_value = MagicMock()  # school exists

    # sa query returns a superadmin user ID
    sa_exec_mock = MagicMock()
    sa_exec_mock.scalars.return_value.first.return_value = "usr-superadmin-1"
    session.execute.return_value = sa_exec_mock

    payload = TeacherEnrollmentCreate(
        email="superadmin@platform.com",
        given_name="Super",
        family_name="Admin",
        designation="Teacher",
        employment_type="PERMANENT",
        joining_date="2026-06-01",
        state_code="IN-KA",
        district_code="IN-KA-BLR-URBAN",
    )

    try:
        await TeacherEnrollmentService.create_employment(
            session=session,
            school_id="sch-school-a",
            payload=payload,
            actor_user_id="usr-admin",
            request_id="req-123",
        )
        assert False, "Should have raised HTTPException 409 for super_admin email"
    except HTTPException as exc:
        assert exc.status_code == 409
        assert "reserved for platform administration" in exc.detail
        print("[PASS] Super-admin email attempt correctly rejected with 409")


async def test_cross_tenant_user_not_hijacked():
    session = AsyncMock()
    session.get.return_value = MagicMock()  # school exists

    # 1. Super-admin check -> None
    sa_exec_mock = MagicMock()
    sa_exec_mock.scalars.return_value.first.return_value = None

    # 2. Tenant-scoped user lookup -> None (user from other tenant not found in this school)
    user_exec_mock = MagicMock()
    user_exec_mock.scalars.return_value.first.return_value = None

    session.execute.side_effect = [sa_exec_mock, user_exec_mock]

    # Mock employee code generation
    TeacherEnrollmentService.generate_unique_employee_code = AsyncMock(return_value="SCH-TCH-001")

    payload = TeacherEnrollmentCreate(
        email="teacher.other@schoolb.com",
        given_name="John",
        family_name="Doe",
        designation="Teacher",
        employment_type="PERMANENT",
        joining_date="2026-06-01",
        state_code="IN-KA",
        district_code="IN-KA-BLR-URBAN",
    )

    with patch("app.services.teacher_enrollment.enforce_and_increment_staff_quota", new_callable=AsyncMock), \
         patch("app.services.teacher_enrollment.record_audit_log", new_callable=AsyncMock):
        resp, temp_pw = await TeacherEnrollmentService.create_employment(
            session=session,
            school_id="sch-school-a",
            payload=payload,
            actor_user_id="usr-admin",
            request_id="req-123",
        )

    # Verify a brand new user was created for sch-school-a
    added_objects = [call.args[0] for call in session.add.call_args_list]
    created_users = [obj for obj in added_objects if isinstance(obj, User)]
    assert len(created_users) == 1
    new_user = created_users[0]
    assert new_user.school_id == "sch-school-a"
    assert new_user.email == "teacher.other@schoolb.com"
    assert temp_pw is not None
    print("[PASS] Cross-tenant user was not hijacked; brand new school-scoped user was created")


async def test_delete_teacher_employment_scoping():
    from app.api.v1.teacher_employments import delete_teacher_employment
    from app.models.teacher_lifecycle import TeacherEmployment

    # Case 1: User belongs to another school -> user must NOT be deleted
    session = AsyncMock()
    emp_mock = MagicMock(spec=TeacherEmployment)
    emp_mock.id = "emp-1"
    emp_mock.school_id = "sch-school-a"
    emp_mock.user_id = "usr-cross-tenant"

    session.scalar.side_effect = [
        emp_mock,  # Emp query
        0,         # remaining_memberships
    ]
    # prof_rows and case_rows
    empty_result = MagicMock()
    empty_result.fetchall.return_value = []
    session.execute.return_value = empty_result

    target_user_mock = MagicMock(spec=User)
    target_user_mock.id = "usr-cross-tenant"
    target_user_mock.school_id = "sch-school-b"  # Belongs to school B!
    target_user_mock.user_type = UserType.TEACHER.value
    session.get.return_value = target_user_mock

    await delete_teacher_employment(
        employment_id="emp-1",
        session=session,
        school_id="sch-school-a",
    )

    # Check delete calls: emp must be deleted, but target_user must NOT be deleted!
    deleted_items = [call.args[0] for call in session.delete.call_args_list]
    assert emp_mock in deleted_items
    assert target_user_mock not in deleted_items
    print("[PASS] Cross-tenant User was NOT deleted on teacher employment delete")

    # Case 2: User belongs to this school but has another membership -> user must NOT be deleted
    session2 = AsyncMock()
    session2.scalar.side_effect = [
        emp_mock,  # Emp query
        1,         # remaining_memberships > 0
    ]
    session2.execute.return_value = empty_result
    target_user_own = MagicMock(spec=User)
    target_user_own.id = "usr-own"
    target_user_own.school_id = "sch-school-a"
    target_user_own.user_type = UserType.TEACHER.value
    session2.get.return_value = target_user_own

    await delete_teacher_employment(
        employment_id="emp-1",
        session=session2,
        school_id="sch-school-a",
    )
    deleted_items2 = [call.args[0] for call in session2.delete.call_args_list]
    assert target_user_own not in deleted_items2
    print("[PASS] User with other active memberships was NOT deleted")

    # Case 3: User is super_admin -> user must NOT be deleted
    session3 = AsyncMock()
    session3.scalar.side_effect = [
        emp_mock,
        0,
    ]
    session3.execute.return_value = empty_result
    target_user_sa = MagicMock(spec=User)
    target_user_sa.id = "usr-sa"
    target_user_sa.school_id = "sch-school-a"
    target_user_sa.user_type = UserType.SUPER_ADMIN.value
    session3.get.return_value = target_user_sa

    await delete_teacher_employment(
        employment_id="emp-1",
        session=session3,
        school_id="sch-school-a",
    )
    deleted_items3 = [call.args[0] for call in session3.delete.call_args_list]
    assert target_user_sa not in deleted_items3
    print("[PASS] Super-admin user was NOT deleted on teacher employment delete")

    # Case 4: Pure local teacher user with 0 remaining memberships -> user IS safely deleted
    session4 = AsyncMock()
    session4.scalar.side_effect = [
        emp_mock,
        0,
    ]
    session4.execute.return_value = empty_result
    target_user_local = MagicMock(spec=User)
    target_user_local.id = "usr-local"
    target_user_local.school_id = "sch-school-a"
    target_user_local.user_type = UserType.TEACHER.value
    session4.get.return_value = target_user_local

    await delete_teacher_employment(
        employment_id="emp-1",
        session=session4,
        school_id="sch-school-a",
    )
    deleted_items4 = [call.args[0] for call in session4.delete.call_args_list]
    assert target_user_local in deleted_items4
    print("[PASS] Local single-membership teacher user cleanly deleted")


async def main():
    await test_super_admin_email_rejected()
    await test_cross_tenant_user_not_hijacked()
    await test_delete_teacher_employment_scoping()
    print("ALL ISSUE 1 VALIDATION CHECKS PASSED!")

if __name__ == "__main__":
    asyncio.run(main())
