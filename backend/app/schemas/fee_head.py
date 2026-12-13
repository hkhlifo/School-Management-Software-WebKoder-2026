from datetime import datetime
from decimal import Decimal
import re
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.fee_head import FeeFrequencyType


class FeeCategoryBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=100, description="Display name for category")
    code: str = Field(..., min_length=2, max_length=50, description="Unique uppercase identifier")
    description: Optional[str] = Field(None, max_length=500)
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def validate_code(cls, v: str) -> str:
        clean = v.strip().upper()
        if not re.match(r"^[A-Z0-9_]+$", clean):
            raise ValueError("Category code must contain only uppercase letters, numbers, and underscores")
        return clean


class FeeCategoryCreate(FeeCategoryBase):
    pass


class FeeCategoryUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=100)
    description: Optional[str] = Field(None, max_length=500)
    is_active: Optional[bool] = None


class FeeCategoryResponse(FeeCategoryBase):
    id: str
    tenant_id: str
    created_at: datetime
    updated_at: datetime
    heads_count: int = 0
    model_config = ConfigDict(from_attributes=True)


class FeeHeadBase(BaseModel):
    category_id: str = Field(..., description="Foreign key to fee category")
    name: str = Field(..., min_length=2, max_length=150, description="Fee head display name")
    code: str = Field(..., min_length=2, max_length=50, description="Unique uppercase code")
    frequency_type: FeeFrequencyType = Field(default=FeeFrequencyType.RECURRING)
    is_refundable: bool = False
    is_taxable: bool = False
    hsn_sac_code: Optional[str] = Field(None, max_length=20)
    gst_rate_pct: Decimal = Field(default=Decimal("0.00"), ge=0, le=28)
    ledger_account_code: str = Field(..., min_length=2, max_length=50, description="Double-entry GL ledger code")
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def validate_code(cls, v: str) -> str:
        clean = v.strip().upper()
        if not re.match(r"^[A-Z0-9_]+$", clean):
            raise ValueError("Fee head code must contain only uppercase letters, numbers, and underscores")
        return clean

    @model_validator(mode="after")
    def validate_tax_fields(self):
        if self.is_taxable:
            if not self.hsn_sac_code or not self.hsn_sac_code.strip():
                raise ValueError("HSN/SAC code is mandatory for taxable fee heads")
            if self.gst_rate_pct is None or self.gst_rate_pct < 0:
                raise ValueError("Valid GST rate % (0-28) is required for taxable fee heads")
        return self


class FeeHeadCreate(FeeHeadBase):
    pass


class FeeHeadUpdate(BaseModel):
    category_id: Optional[str] = None
    name: Optional[str] = Field(None, min_length=2, max_length=150)
    frequency_type: Optional[FeeFrequencyType] = None
    is_refundable: Optional[bool] = None
    is_taxable: Optional[bool] = None
    hsn_sac_code: Optional[str] = None
    gst_rate_pct: Optional[Decimal] = Field(None, ge=0, le=28)
    ledger_account_code: Optional[str] = Field(None, min_length=2, max_length=50)
    is_active: Optional[bool] = None

    @model_validator(mode="after")
    def validate_conditional_tax(self):
        if self.is_taxable is True:
            if self.hsn_sac_code is not None and not self.hsn_sac_code.strip():
                raise ValueError("HSN/SAC code cannot be blank when marked taxable")
        return self


class FeeHeadResponse(FeeHeadBase):
    id: str
    tenant_id: str
    category_name: Optional[str] = None
    category_code: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


class FeeCategoryListResponse(BaseModel):
    success: bool = True
    items: List[FeeCategoryResponse]
    total: int


class FeeHeadListResponse(BaseModel):
    success: bool = True
    items: List[FeeHeadResponse]
    total: int
