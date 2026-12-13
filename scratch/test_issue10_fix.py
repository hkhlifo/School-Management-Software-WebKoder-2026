import os
import sys
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
from fastapi import HTTPException

# Add backend directory to sys.path
backend_dir = r"d:\school_managemtn_antigravity\backend"
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.api.v1.parent.deps import validate_parent_of_student
from app.models.student_lifecycle import (
    GuardianRelationship,
    GuardianVerificationStatus,
    GuardianPermission,
)

class TestIssue10Fix(unittest.IsolatedAsyncioTestCase):

    async def test_unverified_or_revoked_relationship_rejected(self):
        current_user = {"user_id": "usr-p1", "school_id": "sch-1", "role": "parent"}
        session = AsyncMock()

        # 1. No StudentGuardian
        mock_sg_res = MagicMock()
        mock_sg_res.scalar_one_or_none.return_value = None

        # 2. GuardianRelationship with PENDING status
        pending_gr = MagicMock(spec=GuardianRelationship)
        pending_gr.id = "gr-1"
        pending_gr.verification_status = GuardianVerificationStatus.PENDING
        pending_gr.status = "ACTIVE"
        pending_gr.access_status = "ACTIVE"
        mock_gr_res = MagicMock()
        mock_gr_res.scalar_one_or_none.return_value = pending_gr

        # 3. No StudentProfile parent_id
        mock_sp_res = MagicMock()
        mock_sp_res.scalar_one_or_none.return_value = None

        session.execute.side_effect = [mock_sg_res, mock_gr_res, mock_sp_res]

        with self.assertRaises(HTTPException) as cm:
            await validate_parent_of_student("stu-1", current_user, session)
        self.assertEqual(cm.exception.status_code, 403)
        self.assertIn("Student is not linked to authenticated guardian", cm.exception.detail)

    async def test_verified_relationship_accepted(self):
        current_user = {"user_id": "usr-p1", "school_id": "sch-1", "role": "parent"}
        session = AsyncMock()

        # 1. No StudentGuardian
        mock_sg_res = MagicMock()
        mock_sg_res.scalar_one_or_none.return_value = None

        # 2. GuardianRelationship with OTP_VERIFIED status
        verified_gr = MagicMock(spec=GuardianRelationship)
        verified_gr.id = "gr-1"
        verified_gr.verification_status = GuardianVerificationStatus.OTP_VERIFIED
        verified_gr.status = "ACTIVE"
        verified_gr.access_status = "ACTIVE"
        verified_gr.relationship_type = "FATHER"
        verified_gr.has_pickup_permission = True
        verified_gr.is_financial_payer = True
        verified_gr.is_primary_guardian = True
        mock_gr_res = MagicMock()
        mock_gr_res.scalar_one_or_none.return_value = verified_gr

        # 3. Permission query
        mock_perm_res = MagicMock()
        mock_perm_res.scalars.return_value.all.return_value = []

        session.execute.side_effect = [mock_sg_res, mock_gr_res, mock_perm_res]

        link = await validate_parent_of_student("stu-1", current_user, session)
        self.assertEqual(link["relationship_type"], "FATHER")
        self.assertEqual(link["access_status"], "ACTIVE")

    async def test_revoked_permission_filtered_out(self):
        current_user = {"user_id": "usr-p1", "school_id": "sch-1", "role": "parent"}
        session = AsyncMock()

        mock_sg_res = MagicMock()
        mock_sg_res.scalar_one_or_none.return_value = None

        verified_gr = MagicMock(spec=GuardianRelationship)
        verified_gr.id = "gr-1"
        verified_gr.verification_status = GuardianVerificationStatus.ADMIN_APPROVED
        verified_gr.status = "ACTIVE"
        verified_gr.access_status = "ACTIVE"
        verified_gr.relationship_type = "MOTHER"
        verified_gr.has_pickup_permission = False # Default False, but has PICKUP permission
        verified_gr.is_financial_payer = True
        verified_gr.is_primary_guardian = True
        mock_gr_res = MagicMock()
        mock_gr_res.scalar_one_or_none.return_value = verified_gr

        # Active PICKUP permission query returns PICKUP
        active_perm = MagicMock(spec=GuardianPermission)
        active_perm.permission_code = "PICKUP"
        active_perm.revoked_at = None

        mock_perm_res = MagicMock()
        mock_perm_res.scalars.return_value.all.return_value = [active_perm]

        session.execute.side_effect = [mock_sg_res, mock_gr_res, mock_perm_res]

        link = await validate_parent_of_student("stu-1", current_user, session)
        self.assertTrue(link["has_pickup_permission"])

if __name__ == "__main__":
    unittest.main()
