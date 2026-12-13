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
from app.services.student_admission import StudentAdmissionService
from app.schemas.student_enrollment import (
    DirectAdmissionRequest,
    DuplicateCandidate,
    AgeEligibilityCheckResponse,
)
from app.models.student_lifecycle import AgeOverrideRequest, OverrideDecision

async def run_tests():
    print("Testing Medium Issue 25: student-admission-age-override-scope-and-duplicate-bypass...")

    mock_session = AsyncMock()
    mock_session.flush = AsyncMock()

    payload = DirectAdmissionRequest(
        full_name="John Doe",
        date_of_birth=date(2015, 5, 20),
        gender="MALE",
        class_id="cls_10",
        academic_session_id="ay_2026",
        section_id="sec_10A",
        age_override_request_id="aor_1",
    )

    # Test 1: Duplicate check NOT bypassed by age_override_request_id
    duplicate_match = DuplicateCandidate(
        student_id="st_existing",
        full_name="John Doe",
        admission_number="ADM-001",
        date_of_birth=date(2015, 5, 20),
        similarity_score=0.95,
        match_reasons=["name_and_dob"]
    )

    with patch.object(StudentAdmissionService, "check_duplicates", AsyncMock(return_value=[duplicate_match])):
        try:
            await StudentAdmissionService.direct_admit(mock_session, "sch-alpha", payload)
            assert False, "Should have raised 409 for duplicate student even with age_override_request_id"
        except HTTPException as e:
            assert e.status_code == 409
            assert "possible duplicate student record detected" in e.detail.lower()
            print("Test 1 Passed: Duplicate check cannot be bypassed by age_override_request_id.")

    # Test 2: Ineligible age with override for wrong class rejected with 400
    ineligible_age = AgeEligibilityCheckResponse(
        eligible=False,
        calculated_age=10.5,
        minimum_age=14.0,
        maximum_age=16.0,
        reason="Underage",
        cutoff_date=date(2026, 6, 1)
    )

    override_wrong_class = MagicMock(spec=AgeOverrideRequest)
    override_wrong_class.id = "aor_1"
    override_wrong_class.class_id = "cls_8"  # Wrong class!
    override_wrong_class.target_session_id = "ay_2026"
    override_wrong_class.student_candidate_reference = "John Doe"
    override_wrong_class.decision = OverrideDecision.APPROVED

    mock_override_res = MagicMock()
    mock_override_res.scalar_one_or_none.return_value = override_wrong_class
    mock_session.execute.return_value = mock_override_res

    with patch.object(StudentAdmissionService, "check_duplicates", AsyncMock(return_value=[])):
        with patch.object(StudentAdmissionService, "check_age_eligibility", AsyncMock(return_value=ineligible_age)):
            try:
                await StudentAdmissionService.direct_admit(mock_session, "sch-alpha", payload)
                assert False, "Should have raised 400 for override class mismatch"
            except HTTPException as e:
                assert e.status_code == 400
                assert "approved for class" in e.detail
                print("Test 2 Passed: Override class mismatch rejected with 400.")

    # Test 3: Ineligible age with override for wrong session rejected with 400
    override_wrong_session = MagicMock(spec=AgeOverrideRequest)
    override_wrong_session.id = "aor_1"
    override_wrong_session.class_id = "cls_10"
    override_wrong_session.target_session_id = "ay_2024"  # Wrong session!
    override_wrong_session.student_candidate_reference = "John Doe"
    override_wrong_session.decision = OverrideDecision.APPROVED

    mock_override_res.scalar_one_or_none.return_value = override_wrong_session

    with patch.object(StudentAdmissionService, "check_duplicates", AsyncMock(return_value=[])):
        with patch.object(StudentAdmissionService, "check_age_eligibility", AsyncMock(return_value=ineligible_age)):
            try:
                await StudentAdmissionService.direct_admit(mock_session, "sch-alpha", payload)
                assert False, "Should have raised 400 for override session mismatch"
            except HTTPException as e:
                assert e.status_code == 400
                assert "approved for academic session" in e.detail
                print("Test 3 Passed: Override session mismatch rejected with 400.")

    # Test 4: Section belonging to different class rejected with 400
    valid_override = MagicMock(spec=AgeOverrideRequest)
    valid_override.id = "aor_1"
    valid_override.class_id = "cls_10"
    valid_override.target_session_id = "ay_2026"
    valid_override.student_candidate_reference = "John Doe"
    valid_override.decision = OverrideDecision.APPROVED

    # sec_row = (id, capacity, name, class_id)
    sec_row_wrong_class = ("sec_10A", 40, "10-A", "cls_different")

    mock_sec_res = MagicMock()
    mock_sec_res.fetchone.return_value = sec_row_wrong_class

    mock_session.execute.side_effect = [mock_override_res, mock_sec_res]
    mock_override_res.scalar_one_or_none.return_value = valid_override

    with patch.object(StudentAdmissionService, "check_duplicates", AsyncMock(return_value=[])):
        with patch.object(StudentAdmissionService, "check_age_eligibility", AsyncMock(return_value=ineligible_age)):
            try:
                await StudentAdmissionService.direct_admit(mock_session, "sch-alpha", payload)
                assert False, "Should have raised 400 for section class mismatch"
            except HTTPException as e:
                assert e.status_code == 400
                assert "belongs to class" in e.detail
                assert valid_override.decision == OverrideDecision.CONSUMED, "Override should be marked CONSUMED upon verification"
                print("Test 4 Passed: Section class mismatch rejected with 400 & override consumed.")

    print("\nALL Medium 25 tests passed successfully!")

if __name__ == "__main__":
    asyncio.run(run_tests())
