from datetime import date, datetime
from typing import Any, Dict, Generic, List, Optional, TypeVar
from pydantic import BaseModel, ConfigDict, Field

from app.models.academic import AcademicLifecycleStatus

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    success: bool = True
    data: Optional[T] = None
    message: Optional[str] = None
    meta: Dict[str, Any] = Field(default_factory=dict)


# --- Academic Year Schemas ---
class AcademicYearCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=64)
    code: str = Field(..., min_length=2, max_length=32)
    start_date: date
    end_date: date
    description: Optional[str] = Field(None, max_length=500)
    activate_immediately: bool = False
    override_overlap: bool = False
    overlap_reason: Optional[str] = None


class AcademicYearUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=64)
    code: Optional[str] = Field(None, min_length=2, max_length=32)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    description: Optional[str] = Field(None, max_length=500)
    expected_version: Optional[int] = None


class AcademicYearActivateRequest(BaseModel):
    reason: Optional[str] = Field(None, max_length=500)
    confirm_close_previous_year: bool = True


class AcademicYearCloseRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)
    confirm_close_active_terms: bool = True


class AcademicYearReopenRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class AcademicTermResponse(BaseModel):
    id: str
    school_id: str
    academic_year_id: str
    name: str
    code: str
    start_date: date
    end_date: date
    status: AcademicLifecycleStatus
    working_days: List[str]
    periods_per_day: int
    description: Optional[str] = None
    activated_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    version: int

    model_config = ConfigDict(from_attributes=True)


class AcademicYearResponse(BaseModel):
    id: str
    school_id: str
    name: str
    code: str
    start_date: date
    end_date: date
    status: AcademicLifecycleStatus
    description: Optional[str] = None
    activated_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    close_reason: Optional[str] = None
    version: int
    is_current: bool = False
    is_active: bool = False

    model_config = ConfigDict(from_attributes=True)


# --- Academic Term Schemas ---
class AcademicTermCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=128)
    code: str = Field(..., min_length=2, max_length=32)
    start_date: date
    end_date: date
    working_days: List[str] = Field(
        default=["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY"]
    )
    periods_per_day: int = Field(default=7, ge=1, le=20)
    description: Optional[str] = Field(None, max_length=500)


class AcademicTermUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=128)
    code: Optional[str] = Field(None, min_length=2, max_length=32)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    working_days: Optional[List[str]] = None
    periods_per_day: Optional[int] = Field(None, ge=1, le=20)
    description: Optional[str] = Field(None, max_length=500)
    expected_version: Optional[int] = None
