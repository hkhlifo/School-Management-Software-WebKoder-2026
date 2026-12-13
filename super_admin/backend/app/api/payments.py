from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_super_admin
from app.db.session import get_db_session
from app.models import School, SchoolPaymentTransaction

router = APIRouter(
    prefix="/api/v1/super-admin",
    tags=["Super-Admin Payments & Balance Sheet"],
    dependencies=[Depends(get_current_super_admin)],
)

PaymentModeType = Literal["UPI", "BANK_TRANSFER", "CASH", "CHEQUE"]


class BalanceSheetSummary(BaseModel):
    total_schools: int
    active_schools: int
    suspended_schools: int
    deboarded_schools: int
    total_contract_value_inr: Decimal
    total_collected_inr: Decimal
    total_pending_balance_inr: Decimal
    fully_paid_schools_count: int
    partially_paid_schools_count: int
    unpaid_schools_count: int


class SchoolBalanceSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    school_code: str
    name: str
    status: str
    total_agreed_fee: Decimal
    amount_paid: Decimal
    remaining_balance: Decimal
    payment_status: str
    due_date: Optional[date]


class PaymentTransactionItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    school_id: uuid.UUID
    amount_paid: Decimal
    payment_mode: str
    transaction_ref: Optional[str]
    remarks: Optional[str]
    paid_at: datetime


class RecordPaymentRequest(BaseModel):
    amount: Decimal = Field(gt=Decimal("0.00"), decimal_places=2)
    payment_mode: PaymentModeType
    transaction_ref: Optional[str] = Field(default=None, max_length=150)
    remarks: Optional[str] = None


class RecordPaymentResponse(BaseModel):
    payment: PaymentTransactionItem
    school_balance: SchoolBalanceSummary


class FeeAgreementUpdateRequest(BaseModel):
    total_agreed_fee: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"), decimal_places=2)
    due_date: Optional[date] = None


class SchoolPaymentsHistoryResponse(BaseModel):
    school: SchoolBalanceSummary
    transactions: list[PaymentTransactionItem]


async def _get_school_or_404(
    session: AsyncSession,
    school_id: uuid.UUID,
    for_update: bool = False,
) -> School:
    stmt = select(School).where(School.id == school_id)
    if for_update:
        stmt = stmt.with_for_update()
    school = (await session.execute(stmt)).scalar_one_or_none()
    if school is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="School not found",
        )
    return school


@router.get("/balance-sheet/summary", response_model=BalanceSheetSummary)
async def get_balance_sheet_summary(
    session: AsyncSession = Depends(get_db_session),
) -> BalanceSheetSummary:
    """Return live platform-wide school counts and balance sheet totals."""
    is_billable = School.status.in_(["ACTIVE", "SUSPENDED"])

    stmt = select(
        func.count(School.id).label("total_schools"),
        func.coalesce(
            func.sum(case((School.status == "ACTIVE", 1), else_=0)), 0
        ).label("active_schools"),
        func.coalesce(
            func.sum(case((School.status == "SUSPENDED", 1), else_=0)), 0
        ).label("suspended_schools"),
        func.coalesce(
            func.sum(case((School.status == "DEBOARDED", 1), else_=0)), 0
        ).label("deboarded_schools"),
        func.coalesce(
            func.sum(case((is_billable, School.total_agreed_fee), else_=Decimal("0.00"))),
            Decimal("0.00"),
        ).label("total_contract_value_inr"),
        func.coalesce(
            func.sum(case((is_billable, School.amount_paid), else_=Decimal("0.00"))),
            Decimal("0.00"),
        ).label("total_collected_inr"),
        func.coalesce(
            func.sum(case((is_billable, School.remaining_balance), else_=Decimal("0.00"))),
            Decimal("0.00"),
        ).label("total_pending_balance_inr"),
        func.coalesce(
            func.sum(
                case(
                    ((is_billable) & (School.payment_status == "FULLY_PAID"), 1),
                    else_=0,
                )
            ),
            0,
        ).label("fully_paid_schools_count"),
        func.coalesce(
            func.sum(
                case(
                    ((is_billable) & (School.payment_status == "PARTIALLY_PAID"), 1),
                    else_=0,
                )
            ),
            0,
        ).label("partially_paid_schools_count"),
        func.coalesce(
            func.sum(
                case(
                    ((is_billable) & (School.payment_status == "UNPAID"), 1),
                    else_=0,
                )
            ),
            0,
        ).label("unpaid_schools_count"),
    )

    row = (await session.execute(stmt)).one()
    return BalanceSheetSummary(
        total_schools=int(row.total_schools),
        active_schools=int(row.active_schools),
        suspended_schools=int(row.suspended_schools),
        deboarded_schools=int(row.deboarded_schools),
        total_contract_value_inr=Decimal(row.total_contract_value_inr),
        total_collected_inr=Decimal(row.total_collected_inr),
        total_pending_balance_inr=Decimal(row.total_pending_balance_inr),
        fully_paid_schools_count=int(row.fully_paid_schools_count),
        partially_paid_schools_count=int(row.partially_paid_schools_count),
        unpaid_schools_count=int(row.unpaid_schools_count),
    )


@router.post(
    "/schools/{school_id}/payments",
    response_model=RecordPaymentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def record_school_payment(
    school_id: uuid.UUID,
    body: RecordPaymentRequest,
    session: AsyncSession = Depends(get_db_session),
) -> RecordPaymentResponse:
    """Record a new payment installment and update school balance sheet."""
    school = await _get_school_or_404(session, school_id, for_update=True)
    payment_amt = body.amount.quantize(Decimal("0.01"))

    if payment_amt > school.remaining_balance:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Payment amount exceeds remaining balance",
        )

    payment = SchoolPaymentTransaction(
        school_id=school.id,
        amount_paid=payment_amt,
        payment_mode=body.payment_mode,
        transaction_ref=body.transaction_ref.strip() if body.transaction_ref else None,
        remarks=body.remarks.strip() if body.remarks else None,
    )
    session.add(payment)

    school.amount_paid = (Decimal(school.amount_paid or 0) + payment_amt).quantize(Decimal("0.01"))
    school.recalculate_balance()

    await session.commit()
    await session.refresh(payment)
    await session.refresh(school)

    return RecordPaymentResponse(
        payment=PaymentTransactionItem.model_validate(payment),
        school_balance=SchoolBalanceSummary.model_validate(school),
    )


@router.put("/schools/{school_id}/fee-agreement", response_model=SchoolBalanceSummary)
async def update_fee_agreement(
    school_id: uuid.UUID,
    body: FeeAgreementUpdateRequest,
    session: AsyncSession = Depends(get_db_session),
) -> SchoolBalanceSummary:
    """Update a school's total agreed fee or due date and recalculate balance."""
    school = await _get_school_or_404(session, school_id, for_update=True)

    if body.total_agreed_fee is not None:
        agreed_amt = body.total_agreed_fee.quantize(Decimal("0.01"))
        if agreed_amt < Decimal(school.amount_paid or 0):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="total_agreed_fee cannot be less than amount_paid",
            )
        school.total_agreed_fee = agreed_amt

    if "due_date" in body.model_fields_set:
        school.due_date = body.due_date

    school.recalculate_balance()
    await session.commit()
    await session.refresh(school)
    return SchoolBalanceSummary.model_validate(school)


@router.get("/schools/{school_id}/payments", response_model=SchoolPaymentsHistoryResponse)
async def get_school_payments(
    school_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> SchoolPaymentsHistoryResponse:
    """Return school balance summary and chronological payment history."""
    school = await _get_school_or_404(session, school_id)
    txns = (
        await session.execute(
            select(SchoolPaymentTransaction)
            .where(SchoolPaymentTransaction.school_id == school.id)
            .order_by(SchoolPaymentTransaction.paid_at.asc())
        )
    ).scalars().all()

    return SchoolPaymentsHistoryResponse(
        school=SchoolBalanceSummary.model_validate(school),
        transactions=[PaymentTransactionItem.model_validate(t) for t in txns],
    )

