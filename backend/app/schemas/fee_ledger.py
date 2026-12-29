from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, List, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.models.school_communications import ReversalKind

PaymentAmount = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]


class FeeLedgerCreate(BaseModel):
    student_id: str = Field(..., description="Student profile ID")
    academic_year_id: str = Field(..., description="Academic year ID")
    fee_structure_id: Optional[str] = Field(None, description="Optional fee structure ID")
    total_amount: Decimal = Field(..., ge=0, description="Total assigned fee amount")
    due_date: date = Field(..., description="Final payment due date")


class FeeDueDateConfirm(BaseModel):
    academic_year_id: str = Field(..., min_length=1, max_length=50)
    class_id: Optional[str] = Field(None, max_length=50, description="Leave empty for every class")
    due_date: date


class FeePaymentReverse(BaseModel):
    kind: ReversalKind
    reason: str = Field(..., min_length=3, max_length=255)
    reference: Optional[str] = Field(None, max_length=100, description="Bank or refund reference")


class FeePaymentCreate(BaseModel):
    amount: PaymentAmount
    payment_mode: str = Field(default="CASH", min_length=1, max_length=30)
    transaction_ref: Optional[str] = Field(None, max_length=100)
    notes: Optional[str] = Field(None, description="Remarks or comments")


class FeePaymentResponse(BaseModel):
    id: str
    ledger_id: str
    student_id: str
    receipt_number: str
    amount: Decimal
    payment_mode: str
    transaction_ref: Optional[str] = None
    paid_at: datetime
    notes: Optional[str] = None
    reversal_kind: Optional[str] = None
    reversed_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class FeeLedgerResponse(BaseModel):
    id: str
    tenant_id: str
    student_id: str
    student_name: Optional[str] = None
    admission_number: Optional[str] = None
    class_name: Optional[str] = None
    parent_name: Optional[str] = None
    parent_phone: Optional[str] = None
    academic_year_id: str
    academic_year_name: Optional[str] = None
    fee_structure_id: Optional[str] = None
    fee_structure_name: Optional[str] = None
    total_amount: Decimal
    paid_amount: Decimal
    balance_amount: Decimal
    status: str
    due_date: date
    due_date_confirmed: bool = False
    last_payment_date: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    payments: List[FeePaymentResponse] = []

    model_config = ConfigDict(from_attributes=True)


class FeeReminderLogResponse(BaseModel):
    id: str
    ledger_id: str
    student_id: str
    student_name: Optional[str] = None
    recipient_phone: str
    recipient_name: Optional[str] = None
    notified_balance: Decimal
    channel: str
    message_body: str
    delivery_status: str
    sent_at: datetime
    already_reminded: bool = False

    model_config = ConfigDict(from_attributes=True)


class CronRunResponse(BaseModel):
    success: bool
    total_defaulters_found: int
    messages_dispatched: int
    reminders: List[FeeReminderLogResponse]
    skipped: dict[str, int]
