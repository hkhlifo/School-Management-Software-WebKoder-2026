import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.v1.student.deps import require_student
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, Section
from app.models.audit import AuditLog
from app.models.fee_head import FeeHead
from app.models.fee_ledger import FeePayment, StudentFeeLedger
from app.models.fee_structure import FeeStructure, FeeStructureItem
from app.models.school import School
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.user import User
from app.services.fee_ledger_service import FeeLedgerService
from app.services.payment_gateway_service import PaymentGatewayService
from app.services.school_branding import get_school_profile
from app.schemas.fee_ledger import PaymentAmount
from app.services.fee_payment_posting import post_locked_payment

router = APIRouter(prefix="/fees", tags=["Student Fees & Digital Receipts"])


# -----------------------------------------------------------------------------
# Schemas
# -----------------------------------------------------------------------------
class PayFeeInstallmentRequest(BaseModel):
    amount: PaymentAmount
    payment_mode: str = Field("ONLINE_UPI", min_length=1, max_length=30, description="ONLINE_UPI, ONLINE_CARD, NET_BANKING")
    gateway_order_id: Optional[str] = Field(None, description="Authoritative gateway order identifier")
    gateway_payment_id: Optional[str] = Field(None, description="Authoritative gateway payment capture identifier")
    gateway_signature: Optional[str] = Field(None, description="HMAC-SHA256 signature from gateway")
    transaction_ref: Optional[str] = None
    notes: Optional[str] = None


class CreatePaymentOrderRequest(BaseModel):
    amount: PaymentAmount


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
async def _resolve_student_and_enrollment(
    session: AsyncSession, user_id: str, requested_session_id: Optional[str] = None
) -> tuple[StudentProfile, Any]:
    stmt_sp = select(StudentProfile).where(StudentProfile.user_id == user_id)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if not sp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student profile not found.",
        )

    query_enr = (
        select(StudentEnrollment, AcademicYear, Class, Section)
        .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
        .where(StudentEnrollment.student_id == sp.id)
    )

    if requested_session_id:
        query_enr = query_enr.where(StudentEnrollment.academic_year_id == requested_session_id)
    else:
        query_enr = query_enr.where(AcademicYear.status == "ACTIVE")

    enr_row = (await session.execute(query_enr.order_by(StudentEnrollment.created_at.desc()).limit(1))).first()

    if not enr_row:
        # Fallback to any active enrollment
        query_fb = (
            select(StudentEnrollment, AcademicYear, Class, Section)
            .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
            .join(Class, StudentEnrollment.class_id == Class.id)
            .outerjoin(Section, StudentEnrollment.section_id == Section.id)
            .where(StudentEnrollment.student_id == sp.id)
            .order_by(StudentEnrollment.created_at.desc())
            .limit(1)
        )
        enr_row = (await session.execute(query_fb)).first()

    return sp, enr_row


# -----------------------------------------------------------------------------
# Endpoints
# -----------------------------------------------------------------------------
@router.get("/ledger")
async def get_student_fee_ledger(
    academic_year_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Returns authoritative fee ledger, installment schedule, and digital payment receipts
    for the authenticated student in the active or requested academic session.
    """
    user_id = current_user.get("user_id") or current_user.get("sub")
    school_id = current_user.get("school_id") or "sch-main"

    sp, enr_row = await _resolve_student_and_enrollment(session, user_id, academic_year_id)

    class_name = enr_row[2].name if enr_row and enr_row[2] else "Unassigned Class"
    class_id = enr_row[2].id if enr_row and enr_row[2] else None
    section_name = enr_row[3].name if enr_row and enr_row[3] else "Unassigned Section"
    ay_obj = enr_row[1] if enr_row else None
    ay_id = ay_obj.id if ay_obj else sp.current_academic_year_id
    ay_name = ay_obj.name if ay_obj else "2026-2027"

    # Auto-sync ledger from fee structure if available
    try:
        await FeeLedgerService.auto_sync_enrollments_to_ledgers(
            session=session,
            tenant_id=school_id,
            academic_year_id=ay_id,
            class_id=class_id,
        )
    except Exception:
        pass

    # Query or auto-initialize ledger
    stmt_ledger = (
        select(StudentFeeLedger)
        .where(
            StudentFeeLedger.student_id == sp.id,
            StudentFeeLedger.tenant_id == school_id,
        )
        .options(selectinload(StudentFeeLedger.payments))
        .order_by(StudentFeeLedger.created_at.desc())
    )
    if ay_id:
        stmt_ledger = stmt_ledger.where(StudentFeeLedger.academic_year_id == ay_id)

    ledger = (await session.execute(stmt_ledger)).scalars().first()

    if not ledger:
        fs = None
        if class_id and ay_id:
            fs = await session.scalar(
                select(FeeStructure).where(
                    FeeStructure.tenant_id == school_id,
                    FeeStructure.class_id == class_id,
                    FeeStructure.academic_year_id == ay_id,
                    FeeStructure.is_active == True,
                ).limit(1)
            )
        if fs:
            ledger = StudentFeeLedger(
                id=str(uuid.uuid4()),
                tenant_id=school_id,
                student_id=sp.id,
                academic_year_id=ay_id or "ay-2026-2027",
                fee_structure_id=fs.id,
                total_amount=fs.total_amount or Decimal("0.00"),
                paid_amount=Decimal("0.00"),
                status="UNPAID",
                due_date=fs.due_date or date(date.today().year, 12, 31),
            )
            session.add(ledger)
            await session.commit()
            await session.refresh(ledger, attribute_names=["payments"])
        else:
            ledger = StudentFeeLedger(
                id=f"transient-{sp.id}",
                tenant_id=school_id,
                student_id=sp.id,
                academic_year_id=ay_id or "ay-2026-2027",
                fee_structure_id=None,
                total_amount=Decimal("0.00"),
                paid_amount=Decimal("0.00"),
                status="CLEARED",
                due_date=date(date.today().year, 12, 31),
            )
            ledger.payments = []

    total_amount = float(ledger.total_amount)
    paid_amount = float(ledger.paid_amount)
    pending_balance = max(0.0, float(ledger.total_amount - ledger.paid_amount))
    is_overdue = date.today() > ledger.due_date and pending_balance > 0
    overdue_amount = pending_balance if is_overdue else 0.0

    # Build Installments:
    # If FeeStructureItems exist, use them. Otherwise, divide into 3 institutional terms.
    installments: List[Dict[str, Any]] = []
    structure_items: List[FeeStructureItem] = []
    if ledger.fee_structure_id:
        stmt_items = (
            select(FeeStructureItem, FeeHead)
            .join(FeeHead, FeeStructureItem.fee_head_id == FeeHead.id)
            .where(FeeStructureItem.fee_structure_id == ledger.fee_structure_id)
            .order_by(FeeStructureItem.created_at.asc())
        )
        structure_items = (await session.execute(stmt_items)).all()

    if structure_items:
        cumulative_paid = paid_amount
        for idx, (item, head) in enumerate(structure_items):
            item_amt = float(item.amount)
            item_paid = min(cumulative_paid, item_amt)
            cumulative_paid -= item_paid
            item_bal = max(0.0, item_amt - item_paid)
            item_status = "PAID" if item_bal <= 0 else ("PARTIAL" if item_paid > 0 else "PENDING")
            if is_overdue and item_bal > 0:
                item_status = "OVERDUE"

            installments.append({
                "installment_id": f"{ledger.id}:item-{item.id}",
                "installment_name": f"{head.name} ({item.fee_structure.name if hasattr(item, 'fee_structure') and item.fee_structure else 'Term Fee'})",
                "fee_head_name": head.name,
                "due_date": ledger.due_date.isoformat(),
                "amount_due": item_amt,
                "amount_paid": item_paid,
                "balance_amount": item_bal,
                "status": item_status,
                "is_overdue": is_overdue and item_bal > 0,
                "last_payment_date": ledger.last_payment_date.isoformat() if ledger.last_payment_date else None,
                "receipt_number": ledger.payments[0].receipt_number if ledger.payments else None,
                "transaction_id": ledger.payments[0].transaction_ref if ledger.payments else None,
            })
    else:
        # 3 Standard Academic Terms
        term_splits = [
            ("Term 1: Admission & Tuition Fee", 0.40, date(2026, 6, 30)),
            ("Term 2: Mid-Year Academic & Lab Fee", 0.30, date(2026, 10, 31)),
            ("Term 3: Final Assessment & Activity Fee", 0.30, ledger.due_date),
        ]
        cum_paid = paid_amount
        for idx, (t_name, ratio, d_date) in enumerate(term_splits):
            inst_due = round(total_amount * ratio, 2)
            if idx == len(term_splits) - 1:
                # Adjust rounding on last installment
                assigned_prev = sum(round(total_amount * r, 2) for _, r, _ in term_splits[:-1])
                inst_due = round(total_amount - assigned_prev, 2)

            inst_paid = min(cum_paid, inst_due)
            cum_paid -= inst_paid
            inst_bal = max(0.0, round(inst_due - inst_paid, 2))
            term_overdue = date.today() > d_date and inst_bal > 0

            inst_status = "PAID" if inst_bal <= 0 else ("PARTIAL" if inst_paid > 0 else "PENDING")
            if term_overdue:
                inst_status = "OVERDUE"

            installments.append({
                "installment_id": f"{ledger.id}:term-{idx + 1}",
                "installment_name": t_name,
                "fee_head_name": "Composite Academic Fee",
                "due_date": d_date.isoformat(),
                "amount_due": inst_due,
                "amount_paid": inst_paid,
                "balance_amount": inst_bal,
                "status": inst_status,
                "is_overdue": term_overdue,
                "last_payment_date": ledger.last_payment_date.isoformat() if ledger.last_payment_date else None,
                "receipt_number": ledger.payments[0].receipt_number if ledger.payments else None,
                "transaction_id": ledger.payments[0].transaction_ref if ledger.payments else None,
            })

    # Build Receipts
    receipts: List[Dict[str, Any]] = []
    if ledger.payments:
        for p in ledger.payments:
            receipts.append({
                "receipt_id": p.id,
                "receipt_number": p.receipt_number,
                "installment_id": ledger.id,
                "installment_name": "Academic Session Fee Installment",
                "amount_paid": float(p.amount),
                "payment_mode": p.payment_mode,
                "transaction_reference": p.transaction_ref,
                "paid_at": p.paid_at.isoformat(),
            })

    # Summary
    paid_count = sum(1 for inst in installments if inst["status"] == "PAID")
    overdue_count = sum(1 for inst in installments if inst["status"] == "OVERDUE")

    return {
        "student_id": sp.id,
        "admission_number": sp.admission_number,
        "full_name": sp.full_name,
        "class_name": class_name,
        "section_name": section_name,
        "session_name": ay_name,
        "summary": {
            "total_annual_fee": total_amount,
            "total_paid_amount": paid_amount,
            "total_pending_balance": pending_balance,
            "overdue_amount": overdue_amount,
            "installments_total_count": len(installments),
            "installments_paid_count": paid_count,
            "installments_overdue_count": overdue_count,
        },
        "installments": installments,
        "receipts": receipts,
    }


@router.post("/installments/{installment_id}/create-order")
async def create_payment_order(
    installment_id: str,
    payload: CreatePaymentOrderRequest,
    current_user: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Creates an authoritative payment gateway order for a student fee installment.
    """
    user_id = current_user.get("user_id") or current_user.get("sub")
    school_id = current_user.get("school_id")
    if not school_id:
        raise HTTPException(403, "School identity is required for payment.")

    sp, _ = await _resolve_student_and_enrollment(session, user_id)
    raw_ledger_id = installment_id.split(":")[0]

    stmt = select(StudentFeeLedger).where(
        StudentFeeLedger.id == raw_ledger_id,
        StudentFeeLedger.student_id == sp.id,
        StudentFeeLedger.tenant_id == school_id,
    )
    ledger = (await session.execute(stmt)).scalars().first()
    if not ledger:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Installment ledger record not found or does not belong to student.",
        )

    current_balance = (ledger.total_amount - ledger.paid_amount).quantize(Decimal("0.01"))
    if current_balance <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Installment is already paid in full.",
        )
    req_amount = payload.amount
    if req_amount > current_balance:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Payment order amount ₹{req_amount:.2f} exceeds outstanding balance of ₹{current_balance:.2f}.",
        )

    order_data = PaymentGatewayService.create_payment_order(
        school_id=school_id,
        student_id=sp.id,
        ledger_id=ledger.id,
        amount=payload.amount,
    )
    return {"success": True, "order": order_data}


@router.post("/installments/{installment_id}/pay")
async def pay_fee_installment(
    installment_id: str,
    payload: PayFeeInstallmentRequest,
    current_user: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Settles a pending fee installment or balance online with ACID locking,
    authoritative gateway verification, double-payment prevention, and audit trail logging.
    """
    user_id = current_user.get("user_id") or current_user.get("sub")
    school_id = current_user.get("school_id")
    if not school_id:
        raise HTTPException(403, "School identity is required for payment.")

    sp, _ = await _resolve_student_and_enrollment(session, user_id)

    # Resolve raw ledger id: installment_id can be `ledger.id` or `ledger.id:suffix`
    raw_ledger_id = installment_id.split(":")[0]

    # Row lock ledger
    stmt_lock = (
        select(StudentFeeLedger)
        .where(
            StudentFeeLedger.id == raw_ledger_id,
            StudentFeeLedger.student_id == sp.id,
            StudentFeeLedger.tenant_id == school_id,
        )
        .with_for_update()
    )
    ledger = (await session.execute(stmt_lock)).scalars().first()

    if not ledger:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Installment ledger record not found or does not belong to student.",
        )

    current_balance = (ledger.total_amount - ledger.paid_amount).quantize(Decimal("0.01"))
    if current_balance <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Installment is already paid in full.",
        )

    req_amount = payload.amount
    if req_amount <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Payment amount must be greater than zero.",
        )

    if req_amount > current_balance:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Payment amount ₹{req_amount:.2f} exceeds outstanding balance of ₹{current_balance:.2f}.",
        )

    # Authoritative Payment Gateway Verification & Replay Prevention
    effective_payment_id = payload.gateway_payment_id or payload.transaction_ref
    verified_tx_ref = await PaymentGatewayService.verify_gateway_payment(
        session=session,
        school_id=school_id,
        student_id=sp.id,
        ledger_id=ledger.id,
        amount=payload.amount,
        gateway_order_id=payload.gateway_order_id,
        gateway_payment_id=effective_payment_id,
        gateway_signature=payload.gateway_signature,
    )

    payment = await post_locked_payment(
        session, ledger, amount=req_amount, payment_mode=payload.payment_mode,
        transaction_ref=verified_tx_ref, actor_user_id=user_id, notes=payload.notes,
    )
    now_utc = payment.paid_at
    receipt_num = payment.receipt_number
    tx_ref = payment.transaction_ref
    remaining_balance = ledger.total_amount - ledger.paid_amount

    # Emit Audit Log
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=user_id,
        school_id=school_id,
        action="STUDENT_PAID_FEE_INSTALLMENT",
        target_type="fee_installment",
        target_id=str(installment_id),
        details=json.dumps({
            "installment_id": installment_id,
            "ledger_id": ledger.id,
            "student_id": sp.id,
            "receipt_number": receipt_num,
            "amount_paid": str(payment.amount),
            "payment_mode": payload.payment_mode.upper(),
            "transaction_ref": tx_ref,
            "remaining_balance": str(remaining_balance),
        }),
    )
    session.add(audit)

    await session.commit()

    return {
        "success": True,
        "receipt_id": payment.id,
        "receipt_number": payment.receipt_number,
        "amount_paid": float(payment.amount),
        "balance_amount": remaining_balance,
        "payment_mode": payment.payment_mode,
        "transaction_reference": tx_ref,
        "paid_at": payment.paid_at.isoformat(),
        "status": ledger.status,
    }


@router.get("/receipts/{receipt_id}")
async def get_fee_receipt_detail(
    receipt_id: str,
    current_user: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Returns full printable details and cryptographic verification hash for an official fee receipt.
    """
    user_id = current_user.get("user_id") or current_user.get("sub")
    school_id = current_user.get("school_id") or "sch-main"

    sp, enr_row = await _resolve_student_and_enrollment(session, user_id)

    stmt_pay = select(FeePayment).where(
        FeePayment.id == receipt_id,
        FeePayment.student_id == sp.id,
        FeePayment.tenant_id == school_id,
    )
    payment = (await session.execute(stmt_pay)).scalars().first()

    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Receipt not found or access denied.",
        )

    # School details
    school_profile = await get_school_profile(session, school_id)

    class_name = enr_row[2].name if enr_row and enr_row[2] else "General"
    section_name = enr_row[3].name if enr_row and enr_row[3] else "A"
    ay_name = enr_row[1].name if enr_row and enr_row[1] else "2026-2027"

    # Compute tamper-evident SHA-256 hash
    hash_payload = f"{payment.receipt_number}:{sp.admission_number}:{payment.amount}:{payment.paid_at.isoformat()}:{school_id}"
    verification_hash = hashlib.sha256(hash_payload.encode()).hexdigest()[:24].upper()

    return {
        "school_profile": school_profile,
        "school": {
            "name": school_profile["name"],
            "affiliation_number": school_profile["affiliation_number"],
            "affiliation_board": school_profile["affiliation_board"],
            "school_code": school_profile["school_code"],
            "address": school_profile["address_line"],
            "city": school_profile["city"],
            "state": school_profile["state"],
            "pincode": school_profile["pincode"],
            "contact_phone": school_profile["contact_phone"],
            "contact_email": school_profile["contact_email"],
            "school_pan": school_profile["school_pan"],
            "section_80c_registration_no": school_profile["section_80c_registration_no"],
        },
        "receipt": {
            "receipt_id": payment.id,
            "receipt_number": payment.receipt_number,
            "paid_at": payment.paid_at.isoformat(),
            "amount_paid": float(payment.amount),
            "payment_mode": payment.payment_mode,
            "transaction_reference": payment.transaction_ref,
            "notes": payment.notes,
            "verification_hash": verification_hash,
        },
        "student": {
            "student_id": sp.id,
            "full_name": sp.full_name,
            "admission_number": sp.admission_number,
            "class_name": class_name,
            "section_name": section_name,
            "academic_year": ay_name,
        },
    }
