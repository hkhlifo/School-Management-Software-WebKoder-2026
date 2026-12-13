from datetime import date, datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


# --- Class Type Schemas ---
class ClassTypeCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=64)
    code: str = Field(..., min_length=2, max_length=16)
    category: str = Field(..., min_length=2, max_length=32)


class ClassTypeUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=64)
    code: Optional[str] = Field(None, min_length=2, max_length=16)
    category: Optional[str] = Field(None, min_length=2, max_length=32)


class ClassTypeResponse(BaseModel):
    id: str
    name: str
    code: str
    category: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# --- Permanent Class Schemas ---
class ClassCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    class_type_id: str
    order_index: int = Field(default=0)
    has_streams: bool = False


class ClassUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=64)
    class_type_id: Optional[str] = None
    order_index: Optional[int] = None
    has_streams: Optional[bool] = None
    status: Optional[str] = None
    expected_version: Optional[int] = None


class ClassResponse(BaseModel):
    id: str
    school_id: str
    class_type_id: str
    name: str
    order_index: int
    has_streams: bool
    status: str
    is_active: bool
    version: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# --- Academic Class Offering Schemas ---
class AcademicClassOfferingCreate(BaseModel):
    class_id: str
    academic_year_id: str


class AcademicClassOfferingUpdate(BaseModel):
    status: Optional[str] = None
    expected_version: Optional[int] = None


class AcademicClassOfferingResponse(BaseModel):
    id: str
    school_id: str
    class_id: str
    academic_year_id: str
    status: str
    created_at: datetime
    updated_at: datetime
    version: int
    class_name: Optional[str] = None
    academic_year_name: Optional[str] = None
    sections_count: int = 0

    model_config = ConfigDict(from_attributes=True)


# --- Stream Schemas ---
class StreamCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=64)
    code: str = Field(..., min_length=1, max_length=16)
    description: Optional[str] = Field(None, max_length=255)


class StreamUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=64)
    code: Optional[str] = Field(None, min_length=1, max_length=16)
    description: Optional[str] = Field(None, max_length=255)
    status: Optional[str] = None


class StreamResponse(BaseModel):
    id: str
    school_id: str
    name: str
    code: str
    description: Optional[str] = None
    status: str
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# --- Section Schemas ---
class SectionCreate(BaseModel):
    class_offering_id: str
    stream_id: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=50)
    code: str = Field(..., min_length=1, max_length=50)
    capacity: int = Field(default=40, gt=0)
    room_number: Optional[str] = Field(None, max_length=32)


class SectionUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=50)
    code: Optional[str] = Field(None, min_length=1, max_length=50)
    stream_id: Optional[str] = None
    capacity: Optional[int] = Field(None, gt=0)
    room_number: Optional[str] = Field(None, max_length=32)
    status: Optional[str] = None
    expected_version: Optional[int] = None


class SectionResponse(BaseModel):
    id: str
    school_id: str
    class_id: str
    class_offering_id: Optional[str] = None
    stream_id: Optional[str] = None
    name: str
    code: str
    capacity: int
    current_enrollment: int = 0
    room_number: Optional[str] = None
    status: str
    is_active: bool
    version: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# --- Grade Scale Schemas ---
class GradeScaleRuleCreate(BaseModel):
    grade_label: str = Field(..., min_length=1, max_length=16)
    mark_from: float = Field(..., ge=0.0, le=100.0)
    mark_to: float = Field(..., ge=0.0, le=100.0)
    grade_point: float = Field(..., ge=0.0)
    remark: Optional[str] = Field(None, max_length=128)
    sort_order: int = 0


class GradeScaleRuleResponse(BaseModel):
    id: str
    grade_scale_version_id: str
    grade_label: str
    mark_from: float
    mark_to: float
    grade_point: float
    remark: Optional[str] = None
    sort_order: int

    model_config = ConfigDict(from_attributes=True)


class GradeScaleVersionCreate(BaseModel):
    change_reason: Optional[str] = Field(None, max_length=500)
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    rules: List[GradeScaleRuleCreate] = Field(..., min_length=1)


class GradeScaleVersionUpdate(BaseModel):
    change_reason: Optional[str] = Field(None, max_length=500)
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    rules: Optional[List[GradeScaleRuleCreate]] = None


class GradeScaleVersionResponse(BaseModel):
    id: str
    grade_scale_id: str
    version_number: int
    status: str
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    created_by: Optional[str] = None
    change_reason: Optional[str] = None
    published_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    rules: List[GradeScaleRuleResponse] = []

    model_config = ConfigDict(from_attributes=True)


class GradeScaleCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=64)
    class_type_id: Optional[str] = None
    description: Optional[str] = Field(None, max_length=255)


class GradeScaleUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=64)
    class_type_id: Optional[str] = None
    description: Optional[str] = Field(None, max_length=255)
    status: Optional[str] = None


class GradeScaleResponse(BaseModel):
    id: str
    school_id: str
    name: str
    class_type_id: Optional[str] = None
    description: Optional[str] = None
    status: str
    created_at: datetime
    updated_at: datetime
    active_version: Optional[GradeScaleVersionResponse] = None
    versions_count: int = 0

    model_config = ConfigDict(from_attributes=True)


# --- Internal Grade Resolution Contract ---
class GradeResolutionRequest(BaseModel):
    grade_scale_version_id: str
    mark: float = Field(..., ge=0.0, le=100.0)


class GradeResolutionResponse(BaseModel):
    grade_label: str
    grade_point: float
    remark: Optional[str] = None
    rule_id: str
    grade_scale_version_id: str
