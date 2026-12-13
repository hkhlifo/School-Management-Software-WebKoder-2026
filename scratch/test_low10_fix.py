import asyncio
import sys
import os
import json
import uuid
sys.path.insert(0, os.path.abspath("backend"))

from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch
from app.services.student_admission import StudentAdmissionService
from app.schemas.student_enrollment import DirectAdmissionRequest
from app.models.academic import AcademicYear, Class, Section

async def test_admission_idempotency_masking():
    school_id = "school_test"
    payload = DirectAdmissionRequest(
        full_name="Bob Smith",
        date_of_birth=date(2010, 5, 15),
        gender="MALE",
        academic_session_id="ay_123",
        class_id="cls_123",
        section_id="sec_123",
        idempotency_key="idemp-key-xyz",
    )

    session = AsyncMock()
    session.scalar.return_value = 5
    def add_side_effect(obj):
        if hasattr(obj, "id") and getattr(obj, "id") is None:
            obj.id = f"mock-{uuid.uuid4().hex[:8]}"
    session.add = MagicMock(side_effect=add_side_effect)
    # Mock idempotency check returning None (first time execution)
    # Mock academic entities
    ay = AcademicYear(id="ay_123", school_id=school_id, status="ACTIVE")
    cls = MagicMock()
    cls.id = "cls_123"
    cls.school_id = school_id
    sec = MagicMock()
    sec.id = "sec_123"
    sec.school_id = school_id
    sec.class_id = "cls_123"
    sec.capacity = 40

    # Capture queries and params
    executed_sql = []
    executed_params = []
    def exec_side_effect(stmt, params=None, *args, **kwargs):
        res = MagicMock()
        stmt_str = str(stmt)
        executed_sql.append(stmt_str)
        executed_params.append(params)
        if "idempotency_records WHERE" in stmt_str:
            res.scalar_one_or_none.return_value = None
        elif "FROM sections WHERE" in stmt_str:
            res.fetchone.return_value = ("sec_123", 40, "A", "cls_123")
        else:
            res.scalars.return_value.all.return_value = []
            res.scalars.return_value.first.return_value = None
            res.first.return_value = None
            res.fetchone.return_value = None
        return res

    session.execute.side_effect = exec_side_effect

    def get_side_effect(model, pk):
        if model == AcademicYear:
            return ay
        if model == Class:
            return cls
        if model == Section:
            return sec
        return None
    session.get.side_effect = get_side_effect

    from app.schemas.student_enrollment import AgeEligibilityCheckResponse
    with patch.object(StudentAdmissionService, "check_duplicates", AsyncMock(return_value=[])), \
         patch.object(StudentAdmissionService, "check_age_eligibility", AsyncMock(return_value=AgeEligibilityCheckResponse(eligible=True, calculated_age=10, cutoff_date=date(2026, 6, 1), minimum_age=5, maximum_age=16))), \
         patch("app.services.student_admission.enforce_and_increment_student_quota", AsyncMock()), \
         patch("app.services.student_admission.AdmissionNumberService.generate_admission_number", AsyncMock(return_value="ADM-2026-0001")):
        resp = await StudentAdmissionService.direct_admit(
            session=session,
            school_id=school_id,
            payload=payload,
            actor_user_id="user_admin",
        )

        # 1. Caller receives the token for initial handoff
        assert resp.temporary_activation_token is not None
        assert resp.temporary_activation_token != "[REDACTED_AFTER_PROVISIONING]"
        temp_token = resp.temporary_activation_token
        print(f"[PASS] Test 1: Caller receives generated activation token: {temp_token[:4]}...")

        # 2. Check the INSERT INTO idempotency_records query
        idemp_inserts = [
            params for sql, params in zip(executed_sql, executed_params)
            if "INSERT INTO idempotency_records" in sql and params
        ]
        assert len(idemp_inserts) == 1
        idemp_param = idemp_inserts[0]
        res_json = json.loads(idemp_param["res"])
        assert res_json["temporary_activation_token"] == "[REDACTED_AFTER_PROVISIONING]"
        assert temp_token not in idemp_param["res"], "Plaintext password leaked into idempotency table!"
        print("[PASS] Test 2: Idempotency table stores masked password, zero cleartext retention")

if __name__ == "__main__":
    asyncio.run(test_admission_idempotency_masking())
