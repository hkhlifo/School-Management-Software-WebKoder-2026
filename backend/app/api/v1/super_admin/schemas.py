from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional
import uuid
from pydantic import BaseModel, EmailStr, Field, SecretStr


class SuperAdminLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)
    turnstile_token: Optional[str] = None


class SuperAdminUserPayload(BaseModel):
    id: str
    email: str
    name: str
    role: str = "super_admin"
    tenant_id: Optional[str] = None


class SuperAdminLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: SuperAdminUserPayload


class ExpiringTenantItem(BaseModel):
    id: uuid.UUID
    school_code: str
    name: str
    status: str
    subscription_expires_at: Optional[datetime] = None


class TelemetryResponse(BaseModel):
    active_schools: int
    grace_period_schools: int
    suspended_schools: int
    total_schools: int
    total_students: int
    total_faculty: int
    total_revenue_inr: Decimal
    expiring_soon_count: int
    expiring_soon: List[ExpiringTenantItem]


class SubscriptionPlanCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=32)
    name: str = Field(..., min_length=2, max_length=100)
    max_students: int = Field(..., gt=0)
    max_staff: int = Field(..., gt=0)
    annual_price_inr: Decimal = Field(..., ge=0)
    features_json: Dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class SubscriptionPlanUpdate(BaseModel):
    code: Optional[str] = Field(default=None, min_length=2, max_length=32)
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    max_students: Optional[int] = Field(default=None, gt=0)
    max_staff: Optional[int] = Field(default=None, gt=0)
    annual_price_inr: Optional[Decimal] = Field(default=None, ge=0)
    features_json: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None


class SubscriptionPlanResponse(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    max_students: int
    max_staff: int
    annual_price_inr: Decimal
    features_json: Dict[str, Any]
    is_active: bool
    created_at: datetime


class TenantOnboardRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    school_code: str = Field(..., min_length=2, max_length=32)
    slug: Optional[str] = Field(default=None, max_length=64)
    plan_id: Optional[uuid.UUID] = None
    plan_code: Optional[str] = None
    admin_name: Optional[str] = Field(default=None, max_length=255)
    admin_email: EmailStr
    admin_phone: Optional[str] = Field(default=None, max_length=32)
    affiliation_board: Optional[str] = Field(default="CBSE", max_length=32)
    affiliation_number: Optional[str] = Field(default=None, max_length=64)
    udise_code: Optional[str] = Field(default=None, max_length=32)
    logo_url: Optional[str] = Field(default=None, max_length=512)
    primary_color_hex: Optional[str] = Field(default=None, max_length=16)
    address_line: Optional[str] = Field(default=None, max_length=255)
    city: Optional[str] = Field(default=None, max_length=100)
    state: Optional[str] = Field(default="Karnataka", max_length=100)
    pincode: Optional[str] = Field(default=None, max_length=16)
    contact_email: Optional[EmailStr] = None
    contact_phone: Optional[str] = Field(default=None, max_length=32)
    school_pan: Optional[str] = Field(default=None, max_length=16)
    school_gstin: Optional[str] = Field(default=None, max_length=24)
    section_80c_registration_no: Optional[str] = Field(default=None, max_length=64)
    admission_seq_prefix: str = Field(default="ADM", max_length=16)
    receipt_seq_prefix: str = Field(default="RCP", max_length=16)
    subscription_days: int = Field(default=365, gt=0, le=3650)
    grace_period_days: int = Field(default=15, ge=0, le=90)


class TenantSummary(BaseModel):
    purge_available_at: Optional[datetime] = None
    id: uuid.UUID
    school_id: Optional[str] = None
    school_code: str
    slug: str
    name: str
    status: str
    affiliation_board: Optional[str] = None
    plan_id: Optional[uuid.UUID] = None
    plan_code: Optional[str] = None
    plan_name: Optional[str] = None
    max_students: Optional[int] = None
    max_staff: Optional[int] = None
    current_student_count: int = 0
    current_staff_count: int = 0
    subscription_starts_at: Optional[datetime] = None
    subscription_expires_at: Optional[datetime] = None
    suspension_reason: Optional[str] = None
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    created_at: datetime


class ProvisionedAdminCredentials(BaseModel):
    school_code: str
    admin_user_id: str
    admin_email: str
    temporary_password: str
    must_change_password: bool = True


class TenantOnboardResponse(BaseModel):
    tenant: TenantSummary
    credentials: ProvisionedAdminCredentials
    seeded_subjects_count: int


class SchoolPurgeRequest(BaseModel):
    school_code: str = Field(min_length=1, max_length=50)
    password: SecretStr = Field(min_length=1, max_length=1024)


class TenantStatusUpdateRequest(BaseModel):
    status: Literal["ACTIVE", "GRACE_PERIOD", "SUSPENDED", "ARCHIVED"]
    suspension_reason: Optional[str] = None
    grace_period_days: Optional[int] = Field(default=None, ge=0, le=90)


class TenantInvoiceCreateRequest(BaseModel):
    payment_mode: Literal["UPI", "NEFT", "CHEQUE", "RAZORPAY"]
    base_amount_inr: Optional[Decimal] = Field(default=None, gt=0)
    gst_rate_pct: Decimal = Field(default=Decimal("18.0"), ge=0, le=50)
    extend_days: int = Field(default=365, gt=0, le=3650)
    transaction_reference: Optional[str] = Field(default=None, max_length=128)
    notes: Optional[str] = None
    invoice_number: Optional[str] = Field(default=None, max_length=64)
    reactivate: bool = True


class TenantInvoiceResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    invoice_number: str
    plan_id: Optional[uuid.UUID] = None
    billing_period_start: str
    billing_period_end: str
    base_amount_inr: Decimal
    gst_amount_inr: Decimal
    total_amount_inr: Decimal
    payment_status: str
    payment_mode: Optional[str] = None
    transaction_reference: Optional[str] = None
    paid_at: Optional[datetime] = None
    subscription_expires_at: Optional[datetime] = None
    tenant_status: str


class AuditLogItem(BaseModel):
    id: str
    school_id: Optional[str] = None
    actor_user_id: Optional[str] = None
    actor_role: Optional[str] = None
    actor_email: Optional[str] = None
    action: str
    target_type: str
    target_id: Optional[str] = None
    details: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
