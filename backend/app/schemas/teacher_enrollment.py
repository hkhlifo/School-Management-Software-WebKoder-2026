from datetime import date, datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.teacher_lifecycle import (
    AccountStatus,
    DocumentScanStatus,
    EmploymentStatus,
    EmploymentType,
    HandoverResolutionStatus,
    HandoverStatus,
    ImportJobStatus,
    ImportRowStatus,
    VerificationStatus,
)


class TeacherEnrollmentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    given_name: str = Field(..., min_length=1, max_length=100)
    middle_name: Optional[str] = Field(None, max_length=100)
    family_name: Optional[str] = Field(None, max_length=100)
    display_name: Optional[str] = Field(None, max_length=200)
    email: EmailStr
    phone: Optional[str] = Field(None, max_length=32)
    state_code: str = Field(..., min_length=2, max_length=16)
    district_code: str = Field(..., min_length=2, max_length=32)
    address_line_1: Optional[str] = Field(None, max_length=200)
    address_line_2: Optional[str] = Field(None, max_length=200)
    postal_code: Optional[str] = Field(None, max_length=16)
    designation: Optional[str] = Field("Teacher", max_length=100)
    department: Optional[str] = Field(None, max_length=100)
    employment_type: EmploymentType = EmploymentType.PERMANENT
    joining_date: date
    probation_start_date: Optional[date] = None
    probation_end_date: Optional[date] = None
    contract_start_date: Optional[date] = None
    contract_end_date: Optional[date] = None
    specialization: Optional[str] = Field(None, max_length=120)

    @field_validator("probation_end_date")
    @classmethod
    def validate_probation_dates(cls, v, info):
        start = info.data.get("probation_start_date")
        if v and start and v < start:
            raise ValueError("Probation end date must be on or after probation start date.")
        return v

    @field_validator("contract_end_date")
    @classmethod
    def validate_contract_dates(cls, v, info):
        start = info.data.get("contract_start_date")
        if v and start and v < start:
            raise ValueError("Contract end date must be on or after contract start date.")
        return v


class TeacherEmploymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    membership_id: str
    user_id: str
    employee_code: str
    display_name: str
    email: str
    phone: Optional[str] = None
    state_code: Optional[str] = None
    district_code: Optional[str] = None
    designation: Optional[str] = None
    department: Optional[str] = None
    employment_type: str
    specialization: Optional[str] = None
    joining_date: date
    probation_start_date: Optional[date] = None
    probation_end_date: Optional[date] = None
    contract_start_date: Optional[date] = None
    contract_end_date: Optional[date] = None
    employment_status: str
    account_status: str
    must_change_password: bool = False
    separation_effective_date: Optional[date] = None
    archived_at: Optional[datetime] = None
    archive_reason: Optional[str] = None
    row_version: int = 1
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class TeacherEnrollmentSuccessResponse(BaseModel):
    employment: TeacherEmploymentResponse
    temporary_password: Optional[str] = None


class TeacherProfilePatch(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    display_name: Optional[str] = Field(None, min_length=2, max_length=200)
    phone: Optional[str] = Field(None, max_length=32)
    designation: Optional[str] = Field(None, max_length=100)
    department: Optional[str] = Field(None, max_length=100)
    specialization: Optional[str] = Field(None, max_length=120)
    address_line_1: Optional[str] = Field(None, max_length=200)
    address_line_2: Optional[str] = Field(None, max_length=200)
    postal_code: Optional[str] = Field(None, max_length=16)
    row_version: int = Field(..., description="Optimistic locking version")


class TeacherStatusTransitionRequest(BaseModel):
    target_status: EmploymentStatus
    effective_date: Optional[date] = None
    reason: str = Field(..., min_length=3, max_length=1000)
    row_version: int


class TeacherCredentialResetRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class TeacherCredentialResetResponse(BaseModel):
    temporary_password: str
    must_change_password: bool = True
    credential_version: int


class TeacherQualificationCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    qualification_name: str = Field(..., min_length=2, max_length=160)
    field_of_study: Optional[str] = Field(None, max_length=160)
    institution_name: Optional[str] = Field(None, max_length=200)
    awarding_body: Optional[str] = Field(None, max_length=200)
    completion_year: Optional[int] = Field(None, ge=1950, le=2100)
    grade_or_classification: Optional[str] = Field(None, max_length=80)


class TeacherQualificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    teacher_employment_id: str
    qualification_name: str
    field_of_study: Optional[str] = None
    institution_name: Optional[str] = None
    awarding_body: Optional[str] = None
    completion_year: Optional[int] = None
    grade_or_classification: Optional[str] = None
    verification_status: str
    verified_by_user_id: Optional[str] = None
    verified_at: Optional[datetime] = None
    verification_note: Optional[str] = None
    created_at: Optional[datetime] = None


class VerificationDecisionRequest(BaseModel):
    decision: VerificationStatus
    reason: Optional[str] = Field(None, max_length=1000)


class TeacherExperienceCreate(BaseModel):
    organization_name: str = Field(..., min_length=2, max_length=200)
    designation: Optional[str] = Field(None, max_length=120)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    description: Optional[str] = Field(None, max_length=1000)


class TeacherExperienceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    teacher_employment_id: str
    organization_name: str
    designation: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    description: Optional[str] = None


class TeacherDocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    teacher_employment_id: str
    document_type: str
    original_file_name: str
    mime_type_detected: str
    file_size_bytes: int
    scan_status: str
    verification_status: str
    uploaded_by_user_id: str
    verified_at: Optional[datetime] = None
    created_at: Optional[datetime] = None


class TeacherOnboardingTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task_code: str
    task_name: str
    is_required: bool
    task_status: str
    completed_at: Optional[datetime] = None
    waived_at: Optional[datetime] = None
    waiver_reason: Optional[str] = None


class TeacherHandoverInitiateRequest(BaseModel):
    effective_date: date
    reason: str = Field(..., min_length=5, max_length=1000)


class TeacherHandoverItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    dependency_type: str
    source_record_id: str
    title: str
    description: Optional[str] = None
    replacement_membership_id: Optional[str] = None
    resolution_status: str
    resolution_note: Optional[str] = None
    resolved_at: Optional[datetime] = None


class TeacherHandoverCaseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    teacher_employment_id: str
    initiated_by_user_id: str
    effective_date: date
    handover_status: str
    reason: str
    completed_at: Optional[datetime] = None
    items: List[TeacherHandoverItemResponse] = []


class TeacherHandoverItemResolveRequest(BaseModel):
    resolution_status: HandoverResolutionStatus
    replacement_membership_id: Optional[str] = None
    resolution_note: Optional[str] = Field(None, max_length=1000)


class TeacherHandoverCompleteRequest(BaseModel):
    confirm_all_required_items_resolved: bool = True
    reason: str = Field(..., min_length=3, max_length=1000)


class TeacherImportJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    job_status: str
    total_rows: int
    valid_rows: int
    invalid_rows: int
    committed_rows: int
    failed_rows: int
    file_checksum: str
    expires_at: datetime
    created_at: datetime


class TeacherImportRowResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    row_number: int
    row_status: str
    normalized_payload: Dict[str, Any]
    error_codes: Optional[Dict[str, Any]] = None
    created_employment_id: Optional[str] = None


class TeacherImportCommitRequest(BaseModel):
    commit_valid_rows_only: bool = True
    preview_checksum: str
