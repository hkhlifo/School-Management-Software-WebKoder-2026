import asyncio
import sys
import os
sys.path.insert(0, os.path.abspath("backend"))

from datetime import date
from unittest.mock import AsyncMock, MagicMock
from fastapi import HTTPException
from app.services.notification_service import NotificationService
from app.models.student_lifecycle import StudentProfile
from app.models.fee_ledger import StudentFeeLedger

async def test_notification_no_hardcoded_phone():
    session = AsyncMock()
    tenant_id = "school_test"
    student_id = "student_test"

    # Profile without any phone numbers
    prof = StudentProfile(
        id=student_id,
        school_id=tenant_id,
        admission_number="ADM-001",
        full_name="Alice Test",
        primary_contact_number=None,
        secondary_contact_number=None,
        student_mobile=None,
    )
    session.get.return_value = prof
    
    # Mock query executions
    def exec_side_effect(stmt, *args, **kwargs):
        res = MagicMock()
        res.first.return_value = None
        return res
    session.execute.side_effect = exec_side_effect

    # 1. Test get_student_notification_recipient returns None for preferred_phone
    recip = await NotificationService.get_student_notification_recipient(session, student_id, tenant_id)
    assert recip.preferred_phone is None, f"Expected None, got {recip.preferred_phone}"
    print("[PASS] Test 1: Empty phone returns preferred_phone=None")

    # 2. Test fee reminder aborts with 400 instead of leaking to 9876543210
    ledger = StudentFeeLedger(
        id="ledger_test",
        tenant_id=tenant_id,
        student_id=student_id,
        total_amount=1000,
        paid_amount=200,
        due_date=date.today(),
    )
    # When session.get is called for ledger
    def get_side_effect(model, pk):
        if model == StudentFeeLedger:
            return ledger
        if model == StudentProfile:
            return prof
        return None
    session.get.side_effect = get_side_effect

    try:
        await NotificationService.dispatch_fee_payment_reminder(session, tenant_id, "ledger_test")
        assert False, "Should have failed with 400"
    except HTTPException as e:
        assert e.status_code == 400
        assert "No valid contact phone number" in e.detail
        print("[PASS] Test 2: Fee reminder fails closed with 400 when phone is missing")

    # 3. Test attendance alert aborts with 400
    try:
        await NotificationService.dispatch_attendance_absence_alert(session, tenant_id, student_id, date.today())
        assert False, "Should have failed with 400"
    except HTTPException as e:
        assert e.status_code == 400
        assert "No valid contact phone number" in e.detail
        print("[PASS] Test 3: Attendance alert fails closed with 400 when phone is missing")

    # 4. Check codebase files for unwanted 9876543210
    with open("backend/app/services/notification_service.py", "r", encoding="utf-8") as f:
        notif_code = f.read()
    assert "9876543210" not in notif_code, "Found hardcoded phone in notification_service.py!"

    with open("backend/app/services/student_admission.py", "r", encoding="utf-8") as f:
        adm_code = f.read()
    assert "9876543210" not in adm_code, "Found hardcoded phone in student_admission.py!"
    print("[PASS] Test 4: Hardcoded phone completely purged from services")

if __name__ == "__main__":
    asyncio.run(test_notification_no_hardcoded_phone())
