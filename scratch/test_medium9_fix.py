import os
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

from app.models.teacher_lifecycle import EmploymentStatus, TeacherEmployment
from app.models.user import User
from app.schemas.teacher_enrollment import TeacherProfilePatch
from app.services.teacher_lifecycle import TeacherLifecycleService

class TestMedium9Fix(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mock_session = AsyncMock()

    async def test_patch_profile_rejects_inactive_user(self):
        mock_emp = MagicMock(spec=TeacherEmployment)
        mock_emp.user_id = "usr-teach-1"
        mock_emp.row_version = 1
        mock_emp.employment_status = EmploymentStatus.ACTIVE.value

        mock_user = MagicMock(spec=User)
        mock_user.id = "usr-teach-1"
        mock_user.is_active = False  # Deactivated
        mock_user.account_status = "ACTIVE"

        with patch.object(TeacherLifecycleService, "get_employment_or_404", new_callable=AsyncMock) as mock_get_emp:
            mock_get_emp.return_value = mock_emp
            self.mock_session.get.return_value = mock_user

            payload = TeacherProfilePatch(row_version=1, display_name="New Name")
            with self.assertRaises(HTTPException) as ctx:
                await TeacherLifecycleService.patch_profile(
                    session=self.mock_session,
                    school_id="sch-main",
                    employment_id="emp-1",
                    payload=payload,
                    actor_user_id="usr-admin",
                    actor_role="admin",
                )
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("inactive or disabled", ctx.exception.detail)

    async def test_patch_profile_rejects_archived_or_suspended_employment(self):
        mock_emp = MagicMock(spec=TeacherEmployment)
        mock_emp.user_id = "usr-teach-1"
        mock_emp.row_version = 1
        mock_emp.employment_status = EmploymentStatus.ARCHIVED.value

        mock_user = MagicMock(spec=User)
        mock_user.id = "usr-teach-1"
        mock_user.is_active = True
        mock_user.account_status = "ACTIVE"

        with patch.object(TeacherLifecycleService, "get_employment_or_404", new_callable=AsyncMock) as mock_get_emp:
            mock_get_emp.return_value = mock_emp
            self.mock_session.get.return_value = mock_user

            payload = TeacherProfilePatch(row_version=1, display_name="New Name")
            with self.assertRaises(HTTPException) as ctx:
                await TeacherLifecycleService.patch_profile(
                    session=self.mock_session,
                    school_id="sch-main",
                    employment_id="emp-1",
                    payload=payload,
                    actor_user_id="usr-admin",
                    actor_role="admin",
                )
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("Cannot modify profile of a teacher with status", ctx.exception.detail)

    async def test_patch_profile_success_for_active_employment(self):
        from datetime import date, datetime, timezone
        mock_emp = MagicMock(spec=TeacherEmployment)
        mock_emp.id = "emp-1"
        mock_emp.school_id = "sch-main"
        mock_emp.membership_id = "mem-1"
        mock_emp.employee_code = "EMP001"
        mock_emp.employment_type = "PERMANENT"
        mock_emp.joining_date = date(2025, 1, 1)
        mock_emp.probation_start_date = None
        mock_emp.probation_end_date = None
        mock_emp.contract_start_date = None
        mock_emp.contract_end_date = None
        mock_emp.work_shift = "MORNING"
        mock_emp.primary_subject = "Math"
        mock_emp.current_workload_hours = 20
        mock_emp.verification_status = "VERIFIED"
        mock_emp.verification_waived_reason = None
        mock_emp.verified_by_user_id = "usr-admin"
        mock_emp.verified_at = datetime.now(timezone.utc)
        mock_emp.created_at = datetime.now(timezone.utc)
        mock_emp.updated_at = datetime.now(timezone.utc)
        mock_emp.user_id = "usr-teach-1"
        mock_emp.row_version = 1
        mock_emp.employment_status = EmploymentStatus.ACTIVE.value
        mock_emp.designation = "Teacher"
        mock_emp.department = "Science"
        mock_emp.specialization = None

        mock_user = MagicMock(spec=User)
        mock_user.id = "usr-teach-1"
        mock_user.email = "teacher@school.edu"
        mock_user.state = "MH"
        mock_user.district = "PUN"
        mock_user.account_status = "ACTIVE"
        mock_user.is_active = True
        mock_user.name = "Old Name"
        mock_user.phone = "1234567890"

        with patch.object(TeacherLifecycleService, "get_employment_or_404", new_callable=AsyncMock) as mock_get_emp, \
             patch("app.services.teacher_lifecycle.record_audit_log", new_callable=AsyncMock):
            mock_get_emp.return_value = mock_emp
            self.mock_session.get.return_value = mock_user

            payload = TeacherProfilePatch(row_version=1, display_name="Updated Name", phone="9876543210")
            result = await TeacherLifecycleService.patch_profile(
                session=self.mock_session,
                school_id="sch-main",
                employment_id="emp-1",
                payload=payload,
                actor_user_id="usr-admin",
                actor_role="admin",
            )
            self.assertEqual(mock_user.name, "Updated Name")
            self.assertEqual(mock_user.phone, "9876543210")
            self.assertEqual(mock_emp.row_version, 2)

if __name__ == "__main__":
    unittest.main()
