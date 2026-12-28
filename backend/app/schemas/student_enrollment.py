from datetime import date, datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.models.student_lifecycle import (
    EnrollmentStatus,
    GuardianVerificationStatus,
    OverrideDecision,
    PromotionItemStatus,
    PromotionOutcome,
    PromotionRunStatus,
    StudentLifecycleStatus,
)


class GuardianInput(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150)
    phone: Optional[str] = Field(None, max_length=32)
    email: Optional[str] = Field(None, max_length=255)
    relationship_type: str = Field("GUARDIAN", max_length=32)
    is_primary_contact: bool = False
    requested_permissions: List[str] = Field(default_factory=lambda: [
        "VIEW_PROFILE", "VIEW_ATTENDANCE", "VIEW_MARKS", "VIEW_FEES", "VIEW_TIMETABLE", "RECEIVE_NOTIFICATIONS"
    ])


class DirectAdmissionRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150)
    date_of_birth: date
    gender: Optional[str] = None
    primary_contact_number: Optional[str] = Field(None, min_length=7, max_length=32)
    secondary_contact_number: Optional[str] = Field(None, min_length=7, max_length=32)
    student_mobile: Optional[str] = None
    student_email: Optional[str] = None
    address: Optional[Dict[str, Any]] = None
    academic_session_id: str
    class_id: str
    stream_id: Optional[str] = None
    section_id: Optional[str] = None
    guardians: List[GuardianInput] = Field(default_factory=list)
    age_override_request_id: Optional[str] = None
    idempotency_key: Optional[str] = None


class GuardianRelationshipResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    guardian_profile_id: str
    student_id: str
    display_name: str
    relationship_type: str
    is_primary_contact: bool
    verification_status: GuardianVerificationStatus
    verified_at: Optional[datetime] = None
    contact_phone: Optional[str] = None
    contact_email: Optional[str] = None
    permissions: List[str] = Field(default_factory=list)
    login_id: Optional[str] = None  # what the parent signs in with; None means no login
    login_pending: bool = False  # still on the temporary password


class ParentLoginCreateRequest(BaseModel):
    login_id: str = Field(..., max_length=254, description="Email address or phone number")
    guardian_relationship_id: Optional[str] = Field(None, description="Leave out to add a new parent")
    full_name: Optional[str] = Field(None, max_length=150, description="Name of the new parent")
    relationship_type: str = Field("GUARDIAN", max_length=32)


class ParentLoginResponse(BaseModel):
    guardian_relationship_id: str
    name: str
    login_id: str
    temporary_password: Optional[str] = None  # shown once; None when an existing login was reused
    school_code: Optional[str] = None


class StudentPlacementHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    enrollment_id: str
    class_name: str
    section_name: Optional[str] = None
    roll_number: Optional[str] = None
    effective_from: datetime
    effective_to: Optional[datetime] = None
    change_reason: Optional[str] = None


class StudentEnrollmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    student_id: str
    academic_year_id: str
    academic_year_name: Optional[str] = None
    class_id: str
    class_name: Optional[str] = None
    stream_id: Optional[str] = None
    stream_name: Optional[str] = None
    section_id: Optional[str] = None
    section_name: Optional[str] = None
    roll_number: Optional[str] = None
    enrollment_status: EnrollmentStatus
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    created_at: datetime


class StudentProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    user_id: str
    admission_number: str
    full_name: Optional[str] = None
    date_of_birth: Optional[date] = None
    gender: Optional[str] = None
    primary_contact_number: Optional[str] = None
    secondary_contact_number: Optional[str] = None
    student_mobile: Optional[str] = None
    student_email: Optional[str] = None
    address: Optional[Dict[str, Any]] = None
    lifecycle_status: StudentLifecycleStatus
    created_at: datetime
    current_enrollment: Optional[StudentEnrollmentResponse] = None
    guardians: List[GuardianRelationshipResponse] = Field(default_factory=list)


class StudentUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=150)
    date_of_birth: Optional[date] = None
    gender: Optional[str] = None
    primary_contact_number: Optional[str] = Field(None, min_length=7, max_length=32)
    secondary_contact_number: Optional[str] = Field(None, min_length=7, max_length=32)
    student_email: Optional[str] = None
    address: Optional[Dict[str, Any]] = None
    roll_number: Optional[str] = None


class DirectAdmissionResponse(BaseModel):
    student_id: str
    admission_number: str
    enrollment_id: str
    account_status: str
    temporary_activation_token: Optional[str] = None
    guardian_relationships: List[GuardianRelationshipResponse] = Field(default_factory=list)
    request_id: Optional[str] = None


class DuplicateCandidate(BaseModel):
    student_id: str
    admission_number: str
    full_name: Optional[str] = None
    date_of_birth: Optional[date] = None
    guardian_name: Optional[str] = None
    guardian_phone: Optional[str] = None
    similarity_score: float
    match_reasons: List[str]


class AgeEligibilityCheckResponse(BaseModel):
    eligible: bool
    calculated_age: float
    cutoff_date: date
    minimum_age: float
    maximum_age: float
    reason: Optional[str] = None
    requires_override: bool = False


class AgeOverrideRequestCreate(BaseModel):
    student_candidate_reference: str
    target_session_id: str
    class_id: str
    calculated_age: Optional[float] = None
    reason: str = Field(..., min_length=10, max_length=1000)


class AgeOverrideDecisionRequest(BaseModel):
    decision: OverrideDecision
    decision_note: Optional[str] = None


class PlacementChangeRequest(BaseModel):
    target_section_id: str
    target_stream_id: Optional[str] = None
    change_reason: str = Field(..., min_length=5, max_length=500)
    roll_number: Optional[str] = None


class LifecycleTransitionRequest(BaseModel):
    target_status: StudentLifecycleStatus
    reason: str = Field(..., min_length=5, max_length=500)
    transfer_certificate_number: Optional[str] = None


class RolloverPreviewItem(BaseModel):
    student_id: str
    admission_number: str
    full_name: str
    current_class_name: str
    current_stream_name: Optional[str] = None
    current_section_name: str
    outcome: PromotionOutcome
    target_class_id: Optional[str] = None
    target_class_name: Optional[str] = None
    target_section_id: Optional[str] = None
    target_section_name: Optional[str] = None
    is_blocked: bool = False
    block_reason: Optional[str] = None


class RolloverPreviewResponse(BaseModel):
    source_session_id: str
    source_session_name: str
    target_session_id: str
    target_session_name: str
    total_candidates: int
    promoted_count: int
    retained_count: int
    passed_out_count: int
    blocked_count: int
    items: List[RolloverPreviewItem] = Field(default_factory=list)


class RolloverRunRequest(BaseModel):
    target_session_id: str
    idempotency_key: str = Field(..., min_length=16, max_length=128)
    retention_exceptions: List[str] = Field(default_factory=list)  # list of student_ids to retain


class RolloverRunResponse(BaseModel):
    run_id: str
    source_session_id: str
    target_session_id: str
    run_status: PromotionRunStatus
    total_processed: int
    promoted_count: int
    retained_count: int
    passed_out_count: int
    failed_count: int
    completed_at: Optional[datetime] = None


class LoginRequest(BaseModel):
    tenant_code: Optional[str] = "sch-main"
    identifier_type: str = Field("ADMISSION_NUMBER", description="ADMISSION_NUMBER or EMAIL or PHONE")
    identifier: str
    method: str = Field("PASSWORD", description="PASSWORD or OTP")
    password: Optional[str] = None
    otp_challenge_id: Optional[str] = None
    otp_code: Optional[str] = None
    turnstile_token: Optional[str] = None


class OTPChallengeRequest(BaseModel):
    guardian_relationship_id: Optional[str] = None
    phone: Optional[str] = None
    purpose: str = "LOGIN"
    tenant_code: Optional[str] = None
    turnstile_token: Optional[str] = None


class OTPVerifyRequest(BaseModel):
    challenge_id: str
    code: str
    tenant_code: Optional[str] = None
