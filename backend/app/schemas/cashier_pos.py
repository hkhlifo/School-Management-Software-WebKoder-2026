from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field
from app.schemas.fee_ledger import PaymentAmount


class OpenSessionRequest(BaseModel):
    opening_float: Decimal = Field(default=Decimal("0.00"), ge=0, description="Starting cash float in drawer")
    cashier_name: Optional[str] = Field(None, description="Display name of cashier")


class PosCollectRequest(BaseModel):
    student_id: str = Field(..., description="Student profile ID")
    ledger_id: str = Field(..., description="Fee ledger ID")
    amount: PaymentAmount
    amount_tendered: PaymentAmount
    denominations: Dict[str, int] = Field(
        ...,
        description="Denomination breakdown, e.g. {'500': 2, '200': 1, '100': 3, '50': 0, '20': 0, '10': 0, 'coins': 0}"
    )
    notes: Optional[str] = Field(None, description="Optional payment remarks")


class CloseHandoverRequest(BaseModel):
    closing_denominations: Dict[str, int] = Field(..., description="Count of physical notes in drawer at handover")
    closing_cash: Decimal = Field(..., ge=0, description="Total physical cash counted in drawer")
    cashier_signature: str = Field(..., min_length=2, description="Signoff confirmation of cashier")
    cashier_notes: Optional[str] = Field(None, description="Cashier closeout comments")
    supervisor_name: str = Field(..., min_length=2, description="Supervisor / Admin receiving cash")
    supervisor_signature: str = Field(..., min_length=2, description="Supervisor dual-signoff signature")
    supervisor_notes: Optional[str] = Field(None, description="Supervisor verification remarks")


class PosTransactionResponse(BaseModel):
    id: str
    session_id: str
    drawer_expected_cash: Optional[Decimal] = None
    payment_id: str
    student_id: str
    ledger_id: str
    receipt_number: str
    amount_due: Decimal
    amount_tendered: Decimal
    change_returned: Decimal
    denominations: Dict[str, int]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CashierSessionResponse(BaseModel):
    id: str
    tenant_id: str
    cashier_user_id: str
    cashier_name: str
    status: str
    opening_float: Decimal
    total_cash_collected: Decimal
    expected_cash: Decimal
    closing_cash: Optional[Decimal] = None
    cash_difference: Optional[Decimal] = None
    opened_at: datetime
    closed_at: Optional[datetime] = None
    cashier_signature: Optional[str] = None
    cashier_notes: Optional[str] = None
    supervisor_name: Optional[str] = None
    supervisor_signature: Optional[str] = None
    supervisor_notes: Optional[str] = None
    closing_denominations: Optional[Dict[str, int]] = None

    model_config = ConfigDict(from_attributes=True)


class PosReceiptResponse(BaseModel):
    success: bool
    receipt_number: str
    amount_paid: Decimal
    amount_tendered: Decimal
    change_returned: Decimal
    paid_at: str
    student_name: Optional[str] = "Student"
    admission_number: Optional[str] = "—"
    remaining_balance: Decimal
    denominations: Dict[str, int]
    session_id: str
    drawer_expected_cash: Optional[Decimal] = None
    school_profile: Optional[Dict[str, Any]] = None
