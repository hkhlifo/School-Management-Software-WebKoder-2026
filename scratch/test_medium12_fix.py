from decimal import Decimal
import os
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

from app.api.v1.admin.certificates import CertificateType, IssueCertificateRequest, _build_certificate_context, issue_student_certificate
from app.models.academic import AcademicYear, Class, Section
from app.models.fee_structure import FeeStructure
from app.models.student_lifecycle import StudentEnrollment, StudentProfile

class TestMedium12Fix(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mock_session = AsyncMock()
        self.mock_request = MagicMock()
        self.mock_request.client.host = "127.0.0.1"
        self.mock_request.state.request_id = "req-1"

    async def test_build_context_detects_unpaid_fee_structure_without_existing_ledger(self):
        student = MagicMock(spec=StudentProfile)
        student.id = "stu-1"
        student.first_name = "Alice"
        student.last_name = "Smith"
        student.admission_number = "ADM001"
        student.parent_id = None
        student.created_at = None

        enrollment = MagicMock(spec=StudentEnrollment)
        enrollment.enrollment_date = None
        enrollment.roll_number = "10"
        enrollment.academic_year_id = "ay-1"
        enrollment.class_id = "cls-1"
        enrollment.section_id = "sec-1"
        enrollment.stream_id = None

        cls = MagicMock(spec=Class)
        cls.id = "cls-1"
        cls.name = "Grade 10"

        sec = MagicMock(spec=Section)
        sec.id = "sec-1"
        sec.name = "A"

        ay = MagicMock(spec=AcademicYear)
        ay.id = "ay-1"
        ay.name = "2025-2026"

        class_fs = MagicMock(spec=FeeStructure)
        class_fs.id = "fs-1"
        class_fs.total_amount = Decimal("15000.00")

        # Mock DB queries:
        def mock_get(model, pk):
            if model == StudentProfile:
                return student
            elif model == AcademicYear:
                return ay
            elif model == Class:
                return cls
            elif model == Section:
                return sec
            return None
        self.mock_session.get.side_effect = mock_get

        # scalar calls: 1. student, 2. enr, 3. class_fs
        self.mock_session.scalar.side_effect = [student, enrollment, class_fs]

        # Guardian rel query -> None
        mock_rel_res = MagicMock()
        mock_rel_res.first.return_value = None

        # Ledgers query -> empty list [] (no ledger row created yet!)
        mock_ledgers_res = MagicMock()
        mock_ledgers_res.all.return_value = []
        self.mock_session.scalars.return_value = mock_ledgers_res

        # StudentFeeAssignment query -> empty list
        mock_sfa_res = MagicMock()
        mock_sfa_res.all.return_value = []

        self.mock_session.execute.side_effect = [
            mock_rel_res,
            mock_sfa_res,
        ]

        with patch("app.services.fee_ledger_service.FeeLedgerService.auto_sync_enrollments_to_ledgers", new_callable=AsyncMock), \
             patch("app.api.v1.admin.certificates.get_school_profile", new_callable=AsyncMock) as mock_prof:
            mock_prof.return_value = {"school_name": "Test Academy"}
            cert_ctx = await _build_certificate_context(
                self.mock_session,
                school_id="sch-main",
                student_id="stu-1",
                cert_type=CertificateType.TC,
            )

            # Even without an existing StudentFeeLedger row, outstanding dues must be recognized!
            self.assertEqual(cert_ctx["fee_clearance"]["status"], "PENDING_DUES")
            self.assertEqual(cert_ctx["_outstanding_decimal"], Decimal("15000.00"))

    async def test_issue_tc_blocks_when_dues_pending(self):
        payload = IssueCertificateRequest(
            certificate_type=CertificateType.TC,
            force_override=False,
        )
        ctx = {"school_id": "sch-main", "user_id": "usr-admin"}

        fake_cert_ctx = {
            "_outstanding_decimal": Decimal("15000.00"),
            "fee_clearance_status": "PENDING_DUES",
            "academic_year_label": "2025-2026",
        }

        with patch("app.api.v1.admin.certificates._build_certificate_context", new_callable=AsyncMock) as mock_build:
            mock_build.return_value = fake_cert_ctx

            with self.assertRaises(HTTPException) as err:
                await issue_student_certificate(
                    student_id="stu-1",
                    payload=payload,
                    request=self.mock_request,
                    ctx=ctx,
                    session=self.mock_session,
                )
            self.assertEqual(err.exception.status_code, 409)
            self.assertIn("Transfer Certificate blocked", err.exception.detail)

if __name__ == "__main__":
    unittest.main()
