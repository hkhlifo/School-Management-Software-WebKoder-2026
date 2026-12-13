import asyncio
import os
import sys
import hmac
import hashlib
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.abspath("backend"))

from fastapi import HTTPException
from app.api.v1.student.fees import pay_fee_installment, create_payment_order, PayFeeInstallmentRequest, CreatePaymentOrderRequest
from app.api.v1.parent.fees import pay_parent_fee_installment, create_parent_payment_order, ParentPayInstallmentPayload, ParentCreatePaymentOrderPayload, pay_parent_batch_fee_installments, ParentBatchPayPayload
from app.models.fee_ledger import StudentFeeLedger
from app.models.student_lifecycle import StudentProfile
from app.services.payment_gateway_service import PaymentGatewayService


async def test_student_unverified_payment_rejected():
    session = AsyncMock()
    current_user = {"user_id": "usr-stu-1", "school_id": "sch-main"}
    sp_mock = MagicMock(spec=StudentProfile)
    sp_mock.id = "sp-1"

    ledger_mock = MagicMock(spec=StudentFeeLedger)
    ledger_mock.id = "led-1"
    ledger_mock.student_id = "sp-1"
    ledger_mock.tenant_id = "sch-main"
    ledger_mock.total_amount = Decimal("50000.00")
    ledger_mock.paid_amount = Decimal("0.00")

    exec_mock = MagicMock()
    exec_mock.scalars.return_value.first.return_value = ledger_mock
    session.execute.return_value = exec_mock

    # 1. Attacker attempts direct payment without gateway signature
    payload = PayFeeInstallmentRequest(
        amount=50000.0,
        payment_mode="ONLINE_UPI",
        transaction_ref="FAKE-UPI-12345",
    )

    with patch("app.api.v1.student.fees._resolve_student_and_enrollment", return_value=(sp_mock, None)):
        try:
            await pay_fee_installment(
                installment_id="led-1",
                payload=payload,
                current_user=current_user,
                session=session,
            )
            assert False, "Should have raised HTTPException 400 for unverified settlement"
        except HTTPException as exc:
            assert exc.status_code == 400
            assert "Unverified online payment" in exc.detail
            print("[PASS] Direct unverified client settlement correctly rejected with HTTP 400")


async def test_student_forged_signature_rejected():
    session = AsyncMock()
    current_user = {"user_id": "usr-stu-1", "school_id": "sch-main"}
    sp_mock = MagicMock(spec=StudentProfile)
    sp_mock.id = "sp-1"

    ledger_mock = MagicMock(spec=StudentFeeLedger)
    ledger_mock.id = "led-1"
    ledger_mock.student_id = "sp-1"
    ledger_mock.tenant_id = "sch-main"
    ledger_mock.total_amount = Decimal("50000.00")
    ledger_mock.paid_amount = Decimal("0.00")

    # Mock execute returns ledger first, then None for duplicate check
    dup_check_mock = MagicMock()
    dup_check_mock.scalars.return_value.first.return_value = None

    ledger_exec_mock = MagicMock()
    ledger_exec_mock.scalars.return_value.first.return_value = ledger_mock

    session.execute.side_effect = [ledger_exec_mock, dup_check_mock]

    payload = PayFeeInstallmentRequest(
        amount=50000.0,
        payment_mode="ONLINE_UPI",
        gateway_order_id="ord_12345",
        gateway_payment_id="pay_99999",
        gateway_signature="forged_fake_signature_hex_12345",
    )

    with patch("app.api.v1.student.fees._resolve_student_and_enrollment", return_value=(sp_mock, None)):
        try:
            await pay_fee_installment(
                installment_id="led-1",
                payload=payload,
                current_user=current_user,
                session=session,
            )
            assert False, "Should have raised HTTPException 400 for forged signature"
        except HTTPException as exc:
            assert exc.status_code == 400
            assert "Invalid gateway signature" in exc.detail
            print("[PASS] Forged gateway signature correctly rejected with HTTP 400")


async def test_student_verified_payment_and_replay_prevention():
    session = AsyncMock()
    current_user = {"user_id": "usr-stu-1", "school_id": "sch-main"}
    sp_mock = MagicMock(spec=StudentProfile)
    sp_mock.id = "sp-1"
    sp_mock.admission_number = "ADM-001"

    ledger_mock = MagicMock(spec=StudentFeeLedger)
    ledger_mock.id = "led-1"
    ledger_mock.student_id = "sp-1"
    ledger_mock.tenant_id = "sch-main"
    ledger_mock.total_amount = Decimal("50000.00")
    ledger_mock.paid_amount = Decimal("0.00")

    order_id = "ord_valid_12345"
    payment_id = "pay_valid_67890"
    amount = 50000.0

    secret = PaymentGatewayService._get_signing_secret()
    valid_sig = hmac.new(
        secret.encode("utf-8"),
        f"{order_id}|{payment_id}|{amount:.2f}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    payload = PayFeeInstallmentRequest(
        amount=amount,
        payment_mode="ONLINE_UPI",
        gateway_order_id=order_id,
        gateway_payment_id=payment_id,
        gateway_signature=valid_sig,
    )

    # First attempt: No duplicate in DB
    ledger_exec_mock = MagicMock()
    ledger_exec_mock.scalars.return_value.first.return_value = ledger_mock

    dup_check_empty = MagicMock()
    dup_check_empty.scalars.return_value.first.return_value = None

    session.execute.side_effect = [ledger_exec_mock, dup_check_empty]

    with patch("app.api.v1.student.fees._resolve_student_and_enrollment", return_value=(sp_mock, None)), \
         patch("app.api.v1.student.fees.next_fee_receipt_number", new_callable=AsyncMock, return_value="REC-2026-0001"):
        res = await pay_fee_installment(
            installment_id="led-1",
            payload=payload,
            current_user=current_user,
            session=session,
        )

    assert res["success"] is True
    assert res["status"] == "PAID"
    assert res["receipt_number"] == "REC-2026-0001"
    assert float(ledger_mock.paid_amount) == 50000.0
    print("[PASS] Legitimate gateway-verified payment successfully settles ledger")

    # Second attempt: Same payment_id replayed -> must raise 409
    session2 = AsyncMock()
    ledger_mock2 = MagicMock(spec=StudentFeeLedger)
    ledger_mock2.id = "led-1"
    ledger_mock2.student_id = "sp-1"
    ledger_mock2.tenant_id = "sch-main"
    ledger_mock2.total_amount = Decimal("50000.00")
    ledger_mock2.paid_amount = Decimal("0.00")

    ledger_exec_mock2 = MagicMock()
    ledger_exec_mock2.scalars.return_value.first.return_value = ledger_mock2

    dup_check_found = MagicMock()
    dup_check_found.scalars.return_value.first.return_value = "existing-payment-id"
    session2.execute.side_effect = [ledger_exec_mock2, dup_check_found]

    with patch("app.api.v1.student.fees._resolve_student_and_enrollment", return_value=(sp_mock, None)):
        try:
            await pay_fee_installment(
                installment_id="led-1",
                payload=payload,
                current_user=current_user,
                session=session2,
            )
            assert False, "Should have raised HTTPException 409 for replayed payment ID"
        except HTTPException as exc:
            assert exc.status_code == 409
            assert "Duplicate payments are not permitted" in exc.detail
            print("[PASS] Replay attack with same gateway_payment_id correctly rejected with HTTP 409")


async def test_parent_unverified_payment_rejected():
    session = AsyncMock()
    current_user = {"user_id": "usr-parent-1", "school_id": "sch-main"}
    ledger_mock = MagicMock(spec=StudentFeeLedger)
    ledger_mock.id = "led-1"
    ledger_mock.student_id = "sp-1"
    ledger_mock.total_amount = Decimal("50000.00")
    ledger_mock.paid_amount = Decimal("0.00")

    exec_mock = MagicMock()
    exec_mock.scalars.return_value.first.return_value = ledger_mock
    session.execute.return_value = exec_mock

    payload = ParentPayInstallmentPayload(
        amount=50000.0,
        payment_mode="ONLINE_UPI",
        transaction_ref="FAKE-PAR-12345",
    )

    with patch("app.api.v1.parent.fees.validate_parent_of_student", new_callable=AsyncMock), \
         patch("app.api.v1.parent.fees._check_financial_payer_permission", new_callable=AsyncMock, return_value=True):
        try:
            await pay_parent_fee_installment(
                installment_id="led-1",
                payload=payload,
                current_user=current_user,
                session=session,
            )
            assert False, "Should have rejected unverified parent settlement"
        except HTTPException as exc:
            assert exc.status_code == 400
            assert "Unverified online payment" in exc.detail
            print("[PASS] Parent unverified settlement correctly rejected with HTTP 400")


async def test_parent_batch_unverified_rejected():
    session = AsyncMock()
    current_user = {"user_id": "usr-parent-1", "school_id": "sch-main"}

    ledger_mock = MagicMock(spec=StudentFeeLedger)
    ledger_mock.id = "led-1"
    ledger_mock.student_id = "sp-1"
    ledger_mock.total_amount = Decimal("50000.00")
    ledger_mock.paid_amount = Decimal("0.00")

    exec_mock = MagicMock()
    exec_mock.scalars.return_value.all.return_value = [ledger_mock]
    session.execute.return_value = exec_mock

    payload = ParentBatchPayPayload(
        installment_ids=["led-1:term-1"],
        payment_method="ONLINE_UPI",
        transaction_ref="FAKE-BATCH-12345",
    )

    with patch("app.api.v1.parent.fees.validate_parent_of_student", new_callable=AsyncMock), \
         patch("app.api.v1.parent.fees._check_financial_payer_permission", new_callable=AsyncMock, return_value=True):
        try:
            await pay_parent_batch_fee_installments(
                payload=payload,
                current_user=current_user,
                session=session,
            )
            assert False, "Should have rejected unverified parent batch settlement"
        except HTTPException as exc:
            assert exc.status_code == 400
            assert "Unverified online payment" in exc.detail
            print("[PASS] Parent batch unverified settlement correctly rejected with HTTP 400")


async def test_order_creation():
    session = AsyncMock()
    current_user = {"user_id": "usr-stu-1", "school_id": "sch-main"}
    sp_mock = MagicMock(spec=StudentProfile)
    sp_mock.id = "sp-1"

    ledger_mock = MagicMock(spec=StudentFeeLedger)
    ledger_mock.id = "led-1"
    ledger_mock.student_id = "sp-1"
    ledger_mock.tenant_id = "sch-main"
    ledger_mock.total_amount = Decimal("50000.00")
    ledger_mock.paid_amount = Decimal("0.00")

    exec_mock = MagicMock()
    exec_mock.scalars.return_value.first.return_value = ledger_mock
    session.execute.return_value = exec_mock

    payload = CreatePaymentOrderRequest(amount=25000.0)

    with patch("app.api.v1.student.fees._resolve_student_and_enrollment", return_value=(sp_mock, None)):
        res = await create_payment_order(
            installment_id="led-1:term-1",
            payload=payload,
            current_user=current_user,
            session=session,
        )

    assert res["success"] is True
    assert res["order"]["order_id"].startswith("ord_")
    assert res["order"]["amount"] == 25000.0
    assert "order_token" in res["order"]
    print("[PASS] Student payment order creation successfully creates signed order token")


async def main():
    await test_student_unverified_payment_rejected()
    await test_student_forged_signature_rejected()
    await test_student_verified_payment_and_replay_prevention()
    await test_parent_unverified_payment_rejected()
    await test_parent_batch_unverified_rejected()
    await test_order_creation()
    print("ALL ISSUE 2 VALIDATION CHECKS PASSED!")

if __name__ == "__main__":
    asyncio.run(main())
