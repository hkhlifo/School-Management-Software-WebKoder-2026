from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import json
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.v1.parent.deps import require_parent, validate_parent_of_student
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, Section
from app.models.audit import AuditLog
from app.models.fee_head import FeeHead
from app.models.fee_ledger import FeePayment, StudentFeeLedger
from app.models.fee_structure import FeeStructure, FeeStructureItem
from app.services.fee_ledger_service import FeeLedgerService
from app.models.school import School
from app.models.student_lifecycle import (
    GuardianProfile,
    GuardianRelationship,
    StudentEnrollment,
    StudentGuardian,
    StudentProfile,
)
from app.models.user import User
from app.services.payment_gateway_service import PaymentGatewayService
from app.services.payment_confirmation_notifications import PaymentConfirmation, list_payment_confirmations
from app.services.school_branding import get_school_profile
from app.schemas.fee_ledger import PaymentAmount
from app.services.fee_payment_posting import post_locked_payment

router = APIRouter(prefix="/fees", tags=["Parent Ward Fee Ledger & Payments"])


# -----------------------------------------------------------------------------
# Schemas
# -----------------------------------------------------------------------------
class ParentPayInstallmentPayload(BaseModel):
    amount: PaymentAmount
    payment_mode: str = Field("ONLINE_UPI", min_length=1, max_length=30, description="ONLINE_UPI, NET_BANKING, ONLINE_CARD")
    gateway_order_id: Optional[str] = Field(None, description="Authoritative gateway order identifier")
    gateway_payment_id: Optional[str] = Field(None, description="Authoritative gateway payment capture identifier")
    gateway_signature: Optional[str] = Field(None, description="HMAC-SHA256 signature from gateway")
    transaction_ref: Optional[str] = None
    notes: Optional[str] = None


class ParentCreatePaymentOrderPayload(BaseModel):
    amount: PaymentAmount


class ParentBatchPayPayload(BaseModel):
    installment_ids: List[str] = Field(..., min_length=1, max_length=50, description="List of installment IDs to settle atomically")
    payment_method: str = Field("ONLINE_UPI", min_length=1, max_length=30, description="ONLINE_UPI, NET_BANKING, ONLINE_CARD")
    gateway_order_id: Optional[str] = Field(None, description="Authoritative gateway order identifier")
    gateway_payment_id: Optional[str] = Field(None, description="Authoritative gateway payment capture identifier")
    gateway_signature: Optional[str] = Field(None, description="HMAC-SHA256 signature from gateway")
    transaction_ref: Optional[str] = None


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
async def _check_financial_payer_permission(
    session: AsyncSession,
    parent_user_id: str,
    student_id: str,
    school_id: Optional[str] = None,
) -> bool:
    """
    Check if the parent is designated as an authorized financial payer for this ward.
    Delegates to verify_guardian_student_link so GuardianPermission revocations,
    custody status, and verification status are all enforced consistently.
    """
    from app.api.v1.parent.deps import verify_guardian_student_link

    link = await verify_guardian_student_link(
        session=session,
        school_id=school_id or "",
        guardian_user_id=parent_user_id,
        student_id=student_id,
    )
    if not link:
        return False
    return bool(link.get("is_financial_payer", False))


async def _build_ward_installments(
    session: AsyncSession,
    ledger: StudentFeeLedger,
) -> List[Dict[str, Any]]:
    total_amount = float(ledger.total_amount)
    paid_amount = float(ledger.paid_amount)
    pending_balance = max(0.0, float(ledger.total_amount - ledger.paid_amount))
    is_overdue = date.today() > ledger.due_date and pending_balance > 0

    installments: List[Dict[str, Any]] = []

    # If fee structure items exist, use itemized fee heads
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
            item_bal = max(0.0, round(item_amt - item_paid, 2))
            item_status = "PAID" if item_bal <= 0 else ("PARTIAL" if item_paid > 0 else "PENDING")
            if is_overdue and item_bal > 0:
                item_status = "OVERDUE"

            installments.append(
                {
                    "installment_id": f"{ledger.id}:item-{item.id}",
                    "raw_ledger_id": str(ledger.id),
                    "installment_name": head.name,
                    "fee_head_name": head.name,
                    "due_date": ledger.due_date.isoformat(),
                    "amount_due": item_amt,
                    "amount_paid": item_paid,
                    "balance_amount": item_bal,
                    "status": item_status,
                    "is_overdue": is_overdue and item_bal > 0,
                }
            )
    else:
        # 3 Standard Institutional Academic Terms
        term_splits = [
            ("Term 1: Admission & Tuition Fee", 0.40, date(2026, 6, 30)),
            ("Term 2: Mid-Year Academic & Lab Fee", 0.30, date(2026, 10, 31)),
            ("Term 3: Final Assessment & Activity Fee", 0.30, ledger.due_date),
        ]
        cum_paid = paid_amount
        for idx, (t_name, ratio, d_date) in enumerate(term_splits):
            inst_due = round(total_amount * ratio, 2)
            if idx == len(term_splits) - 1:
                assigned_prev = sum(round(total_amount * r, 2) for _, r, _ in term_splits[:-1])
                inst_due = round(total_amount - assigned_prev, 2)

            inst_paid = min(cum_paid, inst_due)
            cum_paid -= inst_paid
            inst_bal = max(0.0, round(inst_due - inst_paid, 2))
            term_overdue = date.today() > d_date and inst_bal > 0

            inst_status = "PAID" if inst_bal <= 0 else ("PARTIAL" if inst_paid > 0 else "PENDING")
            if term_overdue:
                inst_status = "OVERDUE"

            installments.append(
                {
                    "installment_id": f"{ledger.id}:term-{idx + 1}",
                    "raw_ledger_id": str(ledger.id),
                    "installment_name": t_name,
                    "fee_head_name": "Composite Academic Fee",
                    "due_date": d_date.isoformat(),
                    "amount_due": inst_due,
                    "amount_paid": inst_paid,
                    "balance_amount": inst_bal,
                    "status": inst_status,
                    "is_overdue": term_overdue,
                }
            )

    return installments


# -----------------------------------------------------------------------------
# Endpoints
# -----------------------------------------------------------------------------
@router.get("/ledger")
async def get_parent_fee_ledger(
    student_id: Optional[str] = Query(None, description="Optional target ward student ID"),
    include_all_wards: bool = Query(False, description="Whether to return unified family combined ledger"),
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    MC-P11: Single-Ward & Family Combined Fee Ledger.
    Returns installment schedules, itemized balances in INR, and payer authorization.
    """
    user_id = str(current_user.get("user_id") or current_user.get("id") or current_user.get("sub"))
    school_id = current_user.get("school_id") or "sch-main"

    # MULTI-WARD FAMILY COMBINED LEDGER
    if include_all_wards:
        stmt_links = select(StudentGuardian).where(
            StudentGuardian.guardian_user_id == user_id,
            StudentGuardian.access_status == "ACTIVE",
        )
        guardians = (await session.execute(stmt_links)).scalars().all()
        student_ids = [g.student_id for g in guardians]

        if not student_ids:
            # Fallback to GuardianRelationship
            stmt_gr = select(GuardianRelationship).where(
                GuardianRelationship.guardian_id == user_id,
            )
            grs = (await session.execute(stmt_gr)).scalars().all()
            student_ids = [gr.student_id for gr in grs]

        all_installments: List[Dict[str, Any]] = []
        family_wards: List[Dict[str, Any]] = []
        tot_annual = 0.0
        tot_paid = 0.0
        tot_pending = 0.0
        tot_overdue = 0.0

        for sid in student_ids:
            sp = await session.get(StudentProfile, sid)
            if not sp:
                continue

            is_payer = await _check_financial_payer_permission(session, user_id, sid, school_id=school_id)

            # Query enrollment
            stmt_enr = (
                select(StudentEnrollment, Class, Section)
                .join(Class, StudentEnrollment.class_id == Class.id)
                .outerjoin(Section, StudentEnrollment.section_id == Section.id)
                .where(
                    StudentEnrollment.student_id == sp.id,
                    StudentEnrollment.status.in_(["ACTIVE", "ENROLLED"]),
                )
                .order_by(StudentEnrollment.created_at.desc())
            )
            enr_row = (await session.execute(stmt_enr)).first()
            class_name = enr_row[1].name if enr_row and enr_row[1] else "Standard Class"
            sec_name = enr_row[2].name if enr_row and enr_row[2] else "A"

            class_id = enr_row[1].id if enr_row and enr_row[1] else None
            ay_id = enr_row[0].academic_year_id if enr_row and enr_row[0] else sp.current_academic_year_id
            try:
                await FeeLedgerService.auto_sync_enrollments_to_ledgers(
                    session=session,
                    tenant_id=school_id,
                    academic_year_id=ay_id,
                    class_id=class_id,
                )
            except Exception:
                pass

            # Query ledger
            stmt_led = (
                select(StudentFeeLedger)
                .options(selectinload(StudentFeeLedger.payments))
                .where(StudentFeeLedger.student_id == sp.id)
                .order_by(StudentFeeLedger.created_at.desc())
            )
            ledger = (await session.execute(stmt_led)).scalars().first()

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

            w_annual = float(ledger.total_amount)
            w_paid = float(ledger.paid_amount)
            w_pend = max(0.0, w_annual - w_paid)
            w_overdue = w_pend if date.today() > ledger.due_date and w_pend > 0 else 0.0

            tot_annual += w_annual
            tot_paid += w_paid
            tot_pending += w_pend
            tot_overdue += w_overdue

            inst_list = await _build_ward_installments(session, ledger)
            for inst in inst_list:
                inst["student_id"] = str(sp.id)
                inst["student_name"] = sp.full_name
                inst["admission_number"] = sp.admission_number
                inst["class_name"] = f"{class_name}-{sec_name}"
                inst["is_financial_payer"] = is_payer
                all_installments.append(inst)

            family_wards.append(
                {
                    "student_id": str(sp.id),
                    "student_name": sp.full_name,
                    "admission_number": sp.admission_number,
                    "class_name": f"{class_name}-{sec_name}",
                    "annual_fee": w_annual,
                    "paid_amount": w_paid,
                    "pending_balance": w_pend,
                    "is_financial_payer": is_payer,
                }
            )

        return {
            "mode": "FAMILY",
            "family_summary": {
                "total_annual_fee": round(tot_annual, 2),
                "total_paid_amount": round(tot_paid, 2),
                "total_pending_balance": round(tot_pending, 2),
                "overdue_amount": round(tot_overdue, 2),
                "total_wards_count": len(family_wards),
                "total_installments_count": len(all_installments),
                "unpaid_installments_count": sum(1 for i in all_installments if i["status"] in ["PENDING", "PARTIAL", "OVERDUE"]),
            },
            "wards": family_wards,
            "installments": all_installments,
        }

    # SINGLE-WARD LEDGER
    target_sid = student_id
    if not target_sid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="student_id is required when include_all_wards is False.",
        )

    await validate_parent_of_student(target_sid, current_user, session)
    sp = await session.get(StudentProfile, target_sid)
    if not sp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student profile not found.",
        )

    is_payer = await _check_financial_payer_permission(session, user_id, target_sid, school_id=school_id)

    # Enrollment
    stmt_enr = (
        select(StudentEnrollment, Class, Section)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
        .where(StudentEnrollment.student_id == sp.id)
        .order_by(StudentEnrollment.created_at.desc())
    )
    enr_row = (await session.execute(stmt_enr)).first()
    class_name = enr_row[1].name if enr_row and enr_row[1] else "General"
    sec_name = enr_row[2].name if enr_row and enr_row[2] else "A"

    class_id = enr_row[1].id if enr_row and enr_row[1] else None
    ay_id = enr_row[0].academic_year_id if enr_row and enr_row[0] else sp.current_academic_year_id

    try:
        await FeeLedgerService.auto_sync_enrollments_to_ledgers(
            session=session,
            tenant_id=school_id,
            academic_year_id=ay_id,
            class_id=class_id,
        )
    except Exception:
        pass

    # Ledger
    stmt_led = (
        select(StudentFeeLedger)
        .options(selectinload(StudentFeeLedger.payments))
        .where(StudentFeeLedger.student_id == sp.id)
        .order_by(StudentFeeLedger.created_at.desc())
    )
    ledger = (await session.execute(stmt_led)).scalars().first()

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

    installments = await _build_ward_installments(session, ledger)

    receipts: List[Dict[str, Any]] = []
    if ledger.payments:
        for p in ledger.payments:
            receipts.append(
                {
                    "receipt_id": p.id,
                    "receipt_number": p.receipt_number,
                    "amount_paid": float(p.amount),
                    "payment_mode": p.payment_mode,
                    "transaction_reference": p.transaction_ref,
                    "paid_at": p.paid_at.isoformat(),
                }
            )

    return {
        "mode": "SCOPED",
        "student_id": str(sp.id),
        "student_name": sp.full_name,
        "admission_number": sp.admission_number,
        "class_name": f"{class_name}-{sec_name}",
        "is_financial_payer": is_payer,
        "summary": {
            "total_annual_fee": total_amount,
            "total_paid_amount": paid_amount,
            "total_pending_balance": pending_balance,
            "overdue_amount": overdue_amount,
            "installments_total_count": len(installments),
            "installments_paid_count": sum(1 for i in installments if i["status"] == "PAID"),
            "installments_overdue_count": sum(1 for i in installments if i["status"] == "OVERDUE"),
        },
        "installments": installments,
        "receipts": receipts,
    }


@router.post("/installments/{installment_id}/create-order")
async def create_parent_payment_order(
    installment_id: str,
    payload: ParentCreatePaymentOrderPayload,
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Creates an authoritative payment gateway order for a ward's fee installment.
    """
    user_id = str(current_user.get("user_id") or current_user.get("id") or current_user.get("sub"))
    school_id = current_user.get("school_id")
    if not school_id:
        raise HTTPException(403, "School identity is required for payment.")

    raw_ledger_id = installment_id.split(":")[0]

    stmt = select(StudentFeeLedger).where(
        StudentFeeLedger.id == raw_ledger_id,
        StudentFeeLedger.tenant_id == school_id,
    )
    ledger = (await session.execute(stmt)).scalars().first()
    if not ledger:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Fee installment ledger not found.",
        )

    await validate_parent_of_student(str(ledger.student_id), current_user, session)
    is_payer = await _check_financial_payer_permission(session, user_id, str(ledger.student_id), school_id=school_id)
    if not is_payer:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Guardian is not authorized as financial payer for this ward.",
        )

    current_balance = (ledger.total_amount - ledger.paid_amount).quantize(Decimal("0.01"))
    if current_balance <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Fee installment is already paid in full.",
        )

    req_amount = payload.amount
    if req_amount > current_balance:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Payment order amount ₹{req_amount:.2f} exceeds outstanding balance of ₹{current_balance:.2f}.",
        )

    order_data = PaymentGatewayService.create_payment_order(
        school_id=school_id,
        student_id=str(ledger.student_id),
        ledger_id=str(ledger.id),
        amount=payload.amount,
    )
    return {"success": True, "order": order_data}


@router.post("/installments/{installment_id}/pay")
async def pay_parent_fee_installment(
    installment_id: str,
    payload: ParentPayInstallmentPayload,
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    MC-P11: ACID Row-Locked Payment Settlement for Single Fee Installment.
    Enforces financial payer authorization, gateway verification, double-settlement prevention,
    and issues a tamper-evident SHA-256 verifiable digital receipt.
    """
    user_id = str(current_user.get("user_id") or current_user.get("id") or current_user.get("sub"))
    school_id = current_user.get("school_id")
    if not school_id:
        raise HTTPException(403, "School identity is required for payment.")

    raw_ledger_id = installment_id.split(":")[0]

    # 1. Row-level Lock (ACID concurrency guard)
    stmt_lock = (
        select(StudentFeeLedger)
        .where(StudentFeeLedger.id == raw_ledger_id, StudentFeeLedger.tenant_id == school_id)
        .with_for_update()
    )
    ledger = (await session.execute(stmt_lock)).scalars().first()

    if not ledger:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Fee installment ledger not found.",
        )

    # 2. Custody & Payer Authorization Guard
    await validate_parent_of_student(str(ledger.student_id), current_user, session)
    is_payer = await _check_financial_payer_permission(session, user_id, str(ledger.student_id), school_id=school_id)
    if not is_payer:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Guardian is not authorized as financial payer for this ward.",
        )

    # 3. Double-Settlement Guard (prevent cross-portal duplicate payments)
    current_balance = (ledger.total_amount - ledger.paid_amount).quantize(Decimal("0.01"))
    if current_balance <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Fee installment is already paid in full.",
        )

    req_amount = payload.amount
    if req_amount > current_balance:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Payment amount ₹{req_amount:.2f} exceeds outstanding balance of ₹{current_balance:.2f}.",
        )

    # 4. Authoritative Payment Gateway Verification & Replay Prevention
    effective_payment_id = payload.gateway_payment_id or payload.transaction_ref
    verified_tx_ref = await PaymentGatewayService.verify_gateway_payment(
        session=session,
        school_id=school_id,
        student_id=str(ledger.student_id),
        ledger_id=str(ledger.id),
        amount=payload.amount,
        gateway_order_id=payload.gateway_order_id,
        gateway_payment_id=effective_payment_id,
        gateway_signature=payload.gateway_signature,
    )

    sp = await session.get(StudentProfile, ledger.student_id)

    payment = await post_locked_payment(
        session, ledger, amount=req_amount, payment_mode=payload.payment_mode,
        transaction_ref=verified_tx_ref, actor_user_id=user_id, notes=payload.notes,
    )
    now_utc = payment.paid_at
    receipt_num = payment.receipt_number
    tx_ref = payment.transaction_ref
    remaining_balance = ledger.total_amount - ledger.paid_amount

    # Cryptographic Verification Hash
    hash_payload = f"{payment.receipt_number}:{sp.admission_number if sp else ''}:{payment.amount}:{payment.paid_at.isoformat()}:{school_id}"
    verification_hash = hashlib.sha256(hash_payload.encode()).hexdigest()[:24].upper()

    # 6. Audit Trail Emission
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=user_id,
        school_id=school_id,
        action="PARENT_PAID_FEE_INSTALLMENT",
        target_type="fee_installment",
        target_id=str(installment_id),
        details=json.dumps(
            {
                "installment_id": installment_id,
                "ledger_id": str(ledger.id),
                "student_id": str(ledger.student_id),
                "receipt_number": receipt_num,
                "amount_paid": str(payment.amount),
                "payment_mode": payload.payment_mode.upper(),
                "transaction_ref": tx_ref,
                "verification_hash": verification_hash,
                "remaining_balance": str(remaining_balance),
            }
        ),
        created_at=now_utc,
    )
    session.add(audit)

    await session.commit()

    return {
        "status": "success",
        "receipt_id": payment.id,
        "receipt_number": payment.receipt_number,
        "amount_paid": float(payment.amount),
        "balance_amount": remaining_balance,
        "payment_mode": payment.payment_mode,
        "transaction_reference": tx_ref,
        "verification_hash": verification_hash,
        "paid_at": payment.paid_at.isoformat(),
        "ledger_status": ledger.status,
    }


@router.post("/pay-batch")
async def pay_parent_batch_fee_installments(
    payload: ParentBatchPayPayload,
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    MC-P11: Family Combined Checkout Cart.
    Allows settling multiple installments across one or multiple siblings in a single atomic transaction.
    Locks target ledgers sorted by ID to prevent deadlocks.
    """
    user_id = str(current_user.get("user_id") or current_user.get("id") or current_user.get("sub"))
    school_id = current_user.get("school_id")
    if not school_id:
        raise HTTPException(403, "School identity is required for payment.")

    raw_ledger_map: Dict[str, List[str]] = {}
    for inst_id in payload.installment_ids:
        raw_id = inst_id.split(":")[0]
        raw_ledger_map.setdefault(raw_id, []).append(inst_id)

    # Deadlock prevention: sort ledger IDs deterministically
    sorted_ledger_ids = sorted(list(raw_ledger_map.keys()))

    stmt_lock = (
        select(StudentFeeLedger)
        .where(StudentFeeLedger.id.in_(sorted_ledger_ids), StudentFeeLedger.tenant_id == school_id)
        .order_by(StudentFeeLedger.id.asc())
        .with_for_update()
    )
    ledgers = (await session.execute(stmt_lock)).scalars().all()

    if len(ledgers) != len(sorted_ledger_ids):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more target fee ledgers not found.",
        )

    # Verification: check custody and financial payer rights across all wards
    for ledger in ledgers:
        await validate_parent_of_student(str(ledger.student_id), current_user, session)
        is_payer = await _check_financial_payer_permission(session, user_id, str(ledger.student_id), school_id=school_id)
        if not is_payer:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Guardian is not authorized as financial payer for ward {ledger.student_id}.",
            )

        bal = ledger.total_amount - ledger.paid_amount
        if bal <= 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Ledger {ledger.id} is already paid in full.",
            )

    total_batch_amount = sum((l.total_amount - l.paid_amount for l in ledgers), Decimal("0.00"))
    effective_payment_id = payload.gateway_payment_id or payload.transaction_ref
    verified_batch_tx_ref = await PaymentGatewayService.verify_gateway_payment(
        session=session,
        school_id=school_id,
        student_id=str(ledgers[0].student_id),
        ledger_id="batch:" + ":".join(sorted_ledger_ids),
        amount=total_batch_amount,
        gateway_order_id=payload.gateway_order_id,
        gateway_payment_id=effective_payment_id,
        gateway_signature=payload.gateway_signature,
    )

    batch_tx_ref = verified_batch_tx_ref

    receipts_out: List[Dict[str, Any]] = []

    for ledger in ledgers:
        sp = await session.get(StudentProfile, ledger.student_id)
        pay_amount = ledger.total_amount - ledger.paid_amount
        payment = await post_locked_payment(
            session, ledger, amount=pay_amount, payment_mode=payload.payment_method,
            transaction_ref=batch_tx_ref, actor_user_id=user_id, notes="Settled via Family Combined Checkout Cart",
        )
        receipt_num = payment.receipt_number

        # Hash
        hash_payload = f"{receipt_num}:{sp.admission_number if sp else ''}:{payment.amount}:{payment.paid_at.isoformat()}:{school_id}"
        v_hash = hashlib.sha256(hash_payload.encode()).hexdigest()[:24].upper()

        # Audit event for each installment
        for inst_id in raw_ledger_map[str(ledger.id)]:
            audit = AuditLog(
                id=generate_id("aud"),
                school_id=school_id,
                actor_user_id=user_id,
                action="PARENT_PAID_FEE_INSTALLMENT",
                target_type="fee_installment",
                target_id=str(inst_id),
                details=json.dumps(
                    {
                        "installment_id": inst_id,
                        "batch_transaction_ref": batch_tx_ref,
                        "student_id": str(ledger.student_id),
                        "receipt_number": receipt_num,
                        "amount_paid": float(pay_amount),
                        "verification_hash": v_hash,
                    }
                ),
                created_at=payment.paid_at,
            )
            session.add(audit)

        receipts_out.append(
            {
                "receipt_id": payment.id,
                "receipt_number": receipt_num,
                "student_id": str(ledger.student_id),
                "student_name": sp.full_name if sp else "Ward",
                "amount_paid": float(pay_amount),
                "verification_hash": v_hash,
            }
        )

    await session.commit()

    return {
        "status": "success",
        "message": f"Successfully settled {len(receipts_out)} fee ledgers atomically.",
        "batch_transaction_reference": batch_tx_ref,
        "total_amount_paid": float(total_batch_amount),
        "receipts": receipts_out,
    }


@router.get("/payment-confirmations")
async def get_parent_payment_confirmations(
    response: Response,
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
) -> list[PaymentConfirmation]:
    school_id = current_user.get("school_id")
    user_id = current_user.get("user_id")
    if not school_id or not user_id:
        raise HTTPException(403, "School and guardian identity are required.")
    response.headers["Cache-Control"] = "private, no-store"
    return await list_payment_confirmations(session, school_id, user_id)


@router.get("/receipts/{receipt_id}")
async def get_parent_fee_receipt_detail(
    receipt_id: str,
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Returns printable fee receipt details with SHA-256 verification hash,
    guardian details, and Section 80C tuition fee tax breakdown.
    """
    user_id = str(current_user.get("user_id") or current_user.get("id") or current_user.get("sub"))
    school_id = current_user.get("school_id") or "sch-main"

    stmt_pay = select(FeePayment).where(FeePayment.id == receipt_id, FeePayment.tenant_id == school_id)
    payment = (await session.execute(stmt_pay)).scalars().first()

    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Receipt not found.",
        )

    # Custody check
    await validate_parent_of_student(str(payment.student_id), current_user, session)

    sp = await session.get(StudentProfile, payment.student_id)
    school_profile = await get_school_profile(session, school_id)
    parent_user = await session.get(User, user_id)

    # Enrollment
    stmt_enr = (
        select(StudentEnrollment, AcademicYear, Class, Section)
        .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
        .where(StudentEnrollment.student_id == payment.student_id)
        .order_by(StudentEnrollment.created_at.desc())
    )
    enr_row = (await session.execute(stmt_enr)).first()
    class_name = enr_row[2].name if enr_row and enr_row[2] else "General"
    sec_name = enr_row[3].name if enr_row and enr_row[3] else "A"
    ay_name = enr_row[1].name if enr_row and enr_row[1] else "2026-2027"

    # SHA-256 verification hash
    hash_payload = f"{payment.receipt_number}:{sp.admission_number if sp else ''}:{payment.amount}:{payment.paid_at.isoformat()}:{school_id}"
    verification_hash = hashlib.sha256(hash_payload.encode()).hexdigest()[:24].upper()

    amt_paid = float(payment.amount)
    # Section 80C Tuition Fee breakdown
    tuition_component = round(amt_paid * 0.75, 2)
    other_component = round(amt_paid - tuition_component, 2)

    return {
        "status": "success",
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
            "amount_paid": amt_paid,
            "payment_mode": payment.payment_mode,
            "transaction_reference": payment.transaction_ref,
            "notes": payment.notes,
            "verification_hash": verification_hash,
        },
        "student": {
            "student_id": str(sp.id) if sp else payment.student_id,
            "full_name": sp.full_name if sp else "Ward",
            "admission_number": sp.admission_number if sp else "—",
            "class_name": class_name,
            "section_name": sec_name,
            "academic_year": ay_name,
        },
        "guardian": {
            "parent_user_id": user_id,
            "guardian_name": parent_user.name if parent_user else "Authorized Guardian",
            "relationship": "Guardian",
        },
        "section_80c_tax_breakdown": {
            "is_80c_eligible": True,
            "eligible_tuition_fee": tuition_component,
            "non_tuition_fee": other_component,
            "tax_year": ay_name,
            "school_pan": school_profile["school_pan"],
            "section_80c_registration_no": school_profile["section_80c_registration_no"],
            "legal_disclaimer": "Eligible for income tax rebate under Section 80C of the Income Tax Act, 1961 for tuition fee component.",
        },
    }
