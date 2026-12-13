from datetime import date
import os
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import unittest
from unittest.mock import AsyncMock, MagicMock
from fastapi import HTTPException

from app.models.student_lifecycle import StudentProfile
from app.models.user import User
from app.services.notification_service import NotificationService, _resolve_actor_id

class TestMedium17Fix(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mock_session = AsyncMock()
        self.mock_session.add = MagicMock()

    async def test_get_recipient_rejects_cross_tenant_lookup(self):
        student = MagicMock(spec=StudentProfile)
        student.id = "stu-tenant-b"
        student.school_id = "tenant-b"
        self.mock_session.get.return_value = student

        # Caller from tenant-a tries to resolve student from tenant-b -> 404
        with self.assertRaises(HTTPException) as ctx:
            await NotificationService.get_student_notification_recipient(
                session=self.mock_session,
                student_id="stu-tenant-b",
                tenant_id="tenant-a",
            )
        self.assertEqual(ctx.exception.status_code, 404)

    async def test_resolve_actor_id_never_falls_back_to_sch_main(self):
        # Query for user in tenant-b returns None
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = None
        self.mock_session.execute.return_value = mock_user_res

        actor = await _resolve_actor_id(self.mock_session, actor_id=None, school_id="tenant-b")
        # Must not be sch-main or usr-superadmin
        self.assertNotEqual(actor, "usr-superadmin")
        self.assertNotEqual(actor, "sch-main")

    async def test_dispatch_alert_scopes_audit_log_to_tenant(self):
        student = MagicMock(spec=StudentProfile)
        student.id = "stu-1"
        student.school_id = "tenant-x"
        student.full_name = "Bob Jones"
        student.student_mobile = None
        student.first_name = "Bob"
        student.last_name = "Jones"
        student.admission_number = "ADM123"
        student.primary_contact_number = "+919876543210"
        student.secondary_contact_number = "+919876543211"
        self.mock_session.get.return_value = student

        mock_enr_res = MagicMock()
        mock_enr_res.first.return_value = None

        mock_guard_res = MagicMock()
        mock_guard_res.first.return_value = None

        mock_actor_res = MagicMock()
        mock_actor_res.scalars.return_value.first.return_value = "usr-tenant-admin"

        self.mock_session.execute.side_effect = [
            mock_enr_res,
            mock_guard_res,
            mock_actor_res,
        ]

        result = await NotificationService.dispatch_attendance_absence_alert(
            session=self.mock_session,
            tenant_id="tenant-x",
            student_id="stu-1",
            attendance_date=date(2025, 9, 1),
            actor_user_id="usr-tenant-admin",
            school_name="Tenant X School",
        )

        self.assertTrue(result["success"])
        self.assertTrue(self.mock_session.add.called)
        added_audit = self.mock_session.add.call_args[0][0]
        self.assertEqual(added_audit.school_id, "tenant-x")

if __name__ == "__main__":
    unittest.main()
