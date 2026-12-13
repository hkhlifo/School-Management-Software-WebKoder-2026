from datetime import datetime
from decimal import Decimal
import re
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.fee_structure import StudentEnrollmentType


class FeeStructureItemBase(BaseModel):
    fee_head_id: str = Field(..., description="Foreign key to fee head")
    amount: Decimal = Field(..., ge=0, description="Allocated amount in INR")
    is_mandatory: bool = Field(default=True, description="Whether fee is compulsory or optional")


class FeeStructureItemCreate(FeeStructureItemBase):
    pass


class FeeStructureItemResponse(FeeStructureItemBase):
    id: str
    fee_head_name: Optional[str] = None
    fee_head_code: Optional[str] = None
    frequency_type: Optional[str] = None
    is_refundable: Optional[bool] = None

    model_config = ConfigDict(from_attributes=True)


class FeeStructureCreate(BaseModel):
    academic_year_id: str = Field(..., description="Target academic year")
    class_id: str = Field(..., description="Target academic class")
    stream_id: Optional[str] = Field(None, description="Optional stream for higher secondary")
    name: str = Field(..., min_length=2, max_length=150, description="Display name for structure")
    code: str = Field(..., min_length=2, max_length=50, description="Unique uppercase identifier")
    enrollment_type: StudentEnrollmentType = Field(default=StudentEnrollmentType.EXISTING)
    items: List[FeeStructureItemCreate] = Field(..., min_length=1, description="List of fee head allocations")

    @field_validator("code")
    @classmethod
    def validate_code(cls, v: str) -> str:
        clean = v.strip().upper()
        if not re.match(r"^[A-Z0-9_]+$", clean):
            raise ValueError("Structure code must contain only uppercase letters, numbers, and underscores")
        return clean


class FeeStructureUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=150)
    code: Optional[str] = None
    academic_year_id: Optional[str] = None
    class_id: Optional[str] = None
    stream_id: Optional[str] = None
    enrollment_type: Optional[StudentEnrollmentType] = None
    is_active: Optional[bool] = None
    items: Optional[List[FeeStructureItemCreate]] = None


class FeeStructureResponse(BaseModel):
    id: str
    tenant_id: str
    academic_year_id: str
    academic_year_name: Optional[str] = None
    class_id: str
    class_name: Optional[str] = None
    stream_id: Optional[str] = None
    stream_name: Optional[str] = None
    name: str
    code: str
    enrollment_type: StudentEnrollmentType
    version_number: int
    is_locked: bool
    is_active: bool
    total_annual_amount: Decimal = Decimal("0.00")
    items_count: int = 0
    assigned_students_count: int = 0
    items: List[FeeStructureItemResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FeeStructureListResponse(BaseModel):
    success: bool = True
    items: List[FeeStructureResponse]
    total: int


class BulkAssignRequest(BaseModel):
    section_ids: Optional[List[str]] = Field(None, description="Optional filter by specific sections")
    overwrite_existing: bool = Field(default=False, description="Whether to update students already assigned")


class BulkAssignResponse(BaseModel):
    success: bool = True
    assigned_count: int
    skipped_count: int
    total_targeted: int
    message: str
