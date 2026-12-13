from datetime import date, datetime, timezone
from decimal import Decimal
import enum
import hashlib
import json
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.client_ip import get_client_ip
from app.core.dependencies import require_admin
from app.core.tenant_context import resolve_active_school_id
from app.db.base import generate_id
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id
from app.models.academic import AcademicYear, Class, Section, Stream
from app.models.audit import AuditLog
from app.models.fee_head import FeeHead
from app.models.fee_ledger import StudentFeeLedger
from app.models.fee_structure import FeeStructure, FeeStructureItem, StudentFeeAssignment
from app.models.principal import StudentAttendanceRecord
from app.models.student_lifecycle import (
    GuardianProfile,
    GuardianRelationship,
    StudentEnrollment,
    StudentProfile,
)
from app.models.user import User
from app.services.school_branding import get_school_profile
from app.services.tenant_sequence import next_tenant_sequence

router = APIRouter(prefix="/students", tags=["Admin Certificates"])


class CertificateType(str, enum.Enum):
    TC = "TC"
    BONAFIDE = "BONAFIDE"
    FEE_ESTIMATE = "FEE_ESTIMATE"


class IssueCertificateRequest(BaseModel):
    certificate_type: CertificateType
    purpose_or_reason: Optional[str] = Field(default=None, max_length=500)
    conduct_and_character: str = Field(default="GOOD", max_length=120)
    date_of_leaving: Optional[date] = None
    reason_for_leaving: Optional[str] = Field(default=None, max_length=500)
    force_override: bool = False
    override_reason: Optional[str] = Field(default=None, max_length=500)


_CERT_PREFIX_ABBR = {
    CertificateType.TC: "TC",
    CertificateType.BONAFIDE: "BON",
    CertificateType.FEE_ESTIMATE: "FE",
}


def _resolve_school_id(ctx: Dict[str, Any]) -> str:
    sid = ctx.get("school_id") or resolve_active_school_id() or get_current_school_id()
    if not sid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tenant school context missing.",
        )
    return sid


async def _resolve_valid_actor_id(
    session: AsyncSession, actor_user_id: Optional[str]
) -> Optional[str]:
    if not actor_user_id:
        return None
    exists = await session.scalar(select(User.id).where(User.id == actor_user_id))
    return actor_user_id if exists else None


async def _build_certificate_context(
    session: AsyncSession,
    school_id: str,
    student_id: str,
    cert_type: CertificateType,
) -> Dict[str, Any]:
    student = await session.scalar(
        select(StudentProfile).where(
            StudentProfile.id == student_id,
            StudentProfile.school_id == school_id,
        )
    )
    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found in active school.",
        )

    # Latest enrollment for class, section, stream & academic year
    enr = await session.scalar(
        select(StudentEnrollment)
        .where(
            StudentEnrollment.student_id == student.id,
            StudentEnrollment.school_id == school_id,
        )
        .order_by(desc(StudentEnrollment.created_at))
        .limit(1)
    )

    academic_year = None
    class_entity = None
    section_entity = None
    stream_entity = None
    if enr:
        academic_year = await session.get(AcademicYear, enr.academic_year_id)
        class_entity = await session.get(Class, enr.class_id)
        if enr.section_id:
            section_entity = await session.get(Section, enr.section_id)
        if enr.stream_id:
            stream_entity = await session.get(Stream, enr.stream_id)
    elif student.current_academic_year_id:
        academic_year = await session.get(AcademicYear, student.current_academic_year_id)

    if not academic_year:
        academic_year = await session.scalar(
            select(AcademicYear)
            .where(AcademicYear.school_id == school_id, AcademicYear.status == "ACTIVE")
            .limit(1)
        )

    # Primary Guardian resolution
    guardian_name: Optional[str] = None
    rel_stmt = (
        select(GuardianRelationship, GuardianProfile)
        .join(
            GuardianProfile,
            GuardianProfile.id == GuardianRelationship.guardian_profile_id,
        )
        .where(
            GuardianRelationship.student_id == student.id,
            GuardianRelationship.school_id == school_id,
        )
        .order_by(
            desc(GuardianRelationship.is_primary_guardian),
            desc(GuardianRelationship.is_primary_contact),
        )
        .limit(1)
    )
    rel_row = (await session.execute(rel_stmt)).first()
    if rel_row:
        guardian_name = rel_row[1].display_name
    elif student.parent_id:
        parent_user = await session.get(User, student.parent_id)
        if parent_user:
            guardian_name = parent_user.full_name or parent_user.email

    # Fee ledger aggregation (all academic years for this student in tenant)
    try:
        from app.services.fee_ledger_service import FeeLedgerService
        await FeeLedgerService.auto_sync_enrollments_to_ledgers(
            session=session,
            tenant_id=school_id,
            academic_year_id=academic_year.id if academic_year else None,
            class_id=class_entity.id if class_entity else None,
        )
    except Exception:
        pass

    ledgers = (
        await session.scalars(
            select(StudentFeeLedger).where(
                StudentFeeLedger.student_id == student.id,
                StudentFeeLedger.tenant_id == school_id,
            )
        )
    ).all()

    total_billed = sum((Decimal(str(l.total_amount or 0)) for l in ledgers), Decimal("0.00"))
    total_paid = sum((Decimal(str(l.paid_amount or 0)) for l in ledgers), Decimal("0.00"))

    # If no ledgers exist yet, check explicit assignments or class fee structure to prevent clearance bypass
    if not ledgers:
        assigned_stmt = select(StudentFeeAssignment, FeeStructure).join(
            FeeStructure, FeeStructure.id == StudentFeeAssignment.fee_structure_id
        ).where(
            StudentFeeAssignment.student_id == student.id,
            StudentFeeAssignment.tenant_id == school_id,
        )
        assigned_rows = (await session.execute(assigned_stmt)).all()
        if assigned_rows:
            for sfa, fs in assigned_rows:
                fee_amt = Decimal(str(fs.total_amount or 0)) + Decimal(str(sfa.custom_adjustment_amount or 0))
                total_billed += max(Decimal("0.00"), fee_amt)
        elif class_entity and academic_year:
            class_fs = await session.scalar(
                select(FeeStructure).where(
                    FeeStructure.tenant_id == school_id,
                    FeeStructure.class_id == class_entity.id,
                    FeeStructure.academic_year_id == academic_year.id,
                    FeeStructure.is_active == True,
                ).limit(1)
            )
            if class_fs and class_fs.total_amount:
                total_billed += Decimal(str(class_fs.total_amount))

    outstanding_balance = max(Decimal("0.00"), total_billed - total_paid)
    fee_clearance_status = (
        "CLEARED" if outstanding_balance == Decimal("0.00") else "PENDING_DUES"
    )

    # Fee breakdown for Fee Estimation Certificate
    fee_items: List[Dict[str, Any]] = []
    if cert_type == CertificateType.FEE_ESTIMATE:
        structure_ids = [l.fee_structure_id for l in ledgers if l.fee_structure_id]
        target_structure_id = structure_ids[-1] if structure_ids else None
        if not target_structure_id and class_entity and academic_year:
            fs = await session.scalar(
                select(FeeStructure)
                .where(
                    FeeStructure.tenant_id == school_id,
                    FeeStructure.class_id == class_entity.id,
                    FeeStructure.academic_year_id == academic_year.id,
                    FeeStructure.is_active == True,
                )
                .limit(1)
            )
            if fs:
                target_structure_id = fs.id
        if target_structure_id:
            item_rows = (
                await session.execute(
                    select(FeeStructureItem, FeeHead)
                    .join(FeeHead, FeeHead.id == FeeStructureItem.fee_head_id)
                    .where(
                        FeeStructureItem.fee_structure_id == target_structure_id,
                        FeeStructureItem.tenant_id == school_id,
                    )
                )
            ).all()
            for item, head in item_rows:
                fee_items.append(
                    {
                        "head_name": head.name,
                        "head_code": head.code,
                        "amount": float(item.amount),
                        "is_mandatory": bool(item.is_mandatory),
                    }
                )

    # Attendance standing for active/latest session
    att_stmt = select(StudentAttendanceRecord).where(
        StudentAttendanceRecord.student_id == student.id,
        StudentAttendanceRecord.school_id == school_id,
    )
    if academic_year:
        att_stmt = att_stmt.where(
            or_(
                StudentAttendanceRecord.academic_year_id == academic_year.id,
                StudentAttendanceRecord.session_id == academic_year.id,
                StudentAttendanceRecord.academic_year_id.is_(None),
            )
        )
    att_records = (await session.scalars(att_stmt)).all()
    total_working_days = len(att_records)
    present_days = 0.0
    for rec in att_records:
        st = (rec.status or "").upper()
        if rec.attendance_credit is not None and st in ("PRESENT", "LATE", "EXCUSED", "HALF_DAY"):
            present_days += float(rec.attendance_credit)
        elif st in ("PRESENT", "LATE", "EXCUSED"):
            present_days += 1.0
        elif st == "HALF_DAY":
            present_days += 0.5

    attendance_pct = (
        round((present_days / total_working_days) * 100.0, 1)
        if total_working_days > 0
        else None
    )

    school_profile = await get_school_profile(session, school_id)
    ay_code = (
        (academic_year.code or academic_year.name)
        if academic_year
        else str(datetime.now(timezone.utc).year)
    )

    return {
        "certificate_type": cert_type.value,
        "school_profile": school_profile,
        "academic_year_label": ay_code,
        "student": {
            "id": student.id,
            "full_name": student.full_name,
            "admission_number": student.admission_number,
            "date_of_birth": student.date_of_birth.isoformat() if student.date_of_birth else None,
            "gender": student.gender,
            "caste_category": student.caste_category,
            "sats_id": student.sats_id,
            "guardian_name": guardian_name or "On Record",
            "class_name": class_entity.name if class_entity else "N/A",
            "section_name": section_entity.name if section_entity else "N/A",
            "stream_name": stream_entity.name if stream_entity else None,
            "roll_number": enr.roll_number if enr else None,
            "academic_year_name": academic_year.name if academic_year else ay_code,
            "academic_year_code": ay_code,
            "lifecycle_status": str(
                student.lifecycle_status.value
                if hasattr(student.lifecycle_status, "value")
                else student.lifecycle_status
            ),
            "admission_date": student.created_at.date().isoformat() if student.created_at else None,
            "address": student.address,
        },
        "attendance_standing": {
            "total_working_days": total_working_days,
            "days_present": round(present_days, 2),
            "attendance_percentage": attendance_pct,
        },
        "fee_clearance": {
            "total_billed": float(total_billed),
            "total_paid": float(total_paid),
            "outstanding_balance": float(outstanding_balance),
            "status": fee_clearance_status,
            "ledger_count": len(ledgers),
            "fee_items": fee_items,
        },
        "_outstanding_decimal": outstanding_balance,
    }


def _serialize_certificate_response(
    ctx_data: Dict[str, Any],
    *,
    preview_only: bool,
    certificate_number: Optional[str] = None,
    issued_at: Optional[datetime] = None,
    verification_hash: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    payload = {
        "certificate_type": ctx_data["certificate_type"],
        "preview_only": preview_only,
        "certificate_number": certificate_number or "PREVIEW-DRAFT",
        "issued_at": issued_at.isoformat() if issued_at else None,
        "verification_hash": verification_hash,
        "school_profile": ctx_data["school_profile"],
        "student": ctx_data["student"],
        "attendance_standing": ctx_data["attendance_standing"],
        "fee_clearance": ctx_data["fee_clearance"],
    }
    if extra:
        payload.update(extra)
    return payload


@router.get("/{student_id}/certificate-preview")
async def preview_student_certificate(
    student_id: str,
    cert_type: CertificateType = Query(CertificateType.BONAFIDE, alias="type"),
    ctx: Dict[str, Any] = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    school_id = _resolve_school_id(ctx)
    cert_ctx = await _build_certificate_context(session, school_id, student_id, cert_type)
    outstanding = cert_ctx["_outstanding_decimal"]
    eligible_for_tc = (
        cert_type != CertificateType.TC or outstanding == Decimal("0.00")
    )
    return {
        "success": True,
        "data": _serialize_certificate_response(
            cert_ctx,
            preview_only=True,
            extra={
                "tc_fee_clearance_ok": eligible_for_tc,
                "override_applied": False,
                "override_reason": None,
            },
        ),
    }


@router.post("/{student_id}/issue-certificate", status_code=status.HTTP_201_CREATED)
async def issue_student_certificate(
    student_id: str,
    payload: IssueCertificateRequest,
    request: Request,
    ctx: Dict[str, Any] = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    school_id = _resolve_school_id(ctx)
    cert_ctx = await _build_certificate_context(
        session, school_id, student_id, payload.certificate_type
    )
    outstanding = cert_ctx["_outstanding_decimal"]

    # Statutory Fee-Clearance Guard for Transfer Certificate
    if payload.certificate_type == CertificateType.TC and outstanding > Decimal("0.00"):
        if not payload.force_override:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Transfer Certificate blocked: Student has outstanding fee balance of "
                    f"₹{outstanding:.2f}. Clear dues or pass force_override=True with an override_reason."
                ),
            )
        if not (payload.override_reason or "").strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="override_reason is mandatory when force_override=True.",
            )

    now_utc = datetime.now(timezone.utc)
    ay_label = cert_ctx["academic_year_label"]
    seq_val, tenant = await next_tenant_sequence(
        session=session,
        school_id=school_id,
        sequence_type="CERTIFICATE",
        academic_year_label=ay_label,
    )

    school_code = (
        cert_ctx["school_profile"].get("school_code") or "SCH"
    ).strip().upper()
    type_abbr = _CERT_PREFIX_ABBR[payload.certificate_type]
    if tenant is not None and seq_val > 0:
        certificate_number = f"{school_code}-{type_abbr}-{ay_label}-{seq_val:04d}"
    else:
        certificate_number = (
            f"{school_code}-{type_abbr}-{ay_label}-{uuid.uuid4().hex[:6].upper()}"
        )

    student_info = cert_ctx["student"]
    hash_seed = (
        f"{certificate_number}:{student_info['id']}:{student_info['admission_number']}:"
        f"{payload.certificate_type.value}:{outstanding:.2f}:{now_utc.isoformat()}:{school_id}"
    )
    verification_hash = hashlib.sha256(hash_seed.encode()).hexdigest().upper()

    valid_actor = await _resolve_valid_actor_id(session, ctx.get("user_id"))
    override_reason_clean = (
        payload.override_reason.strip()
        if payload.force_override and payload.override_reason
        else None
    )

    session.add(
        AuditLog(
            id=generate_id("aud"),
            school_id=school_id,
            actor_user_id=valid_actor,
            action="ADMIN_ISSUED_STUDENT_CERTIFICATE",
            target_type="STUDENT_CERTIFICATE",
            target_id=certificate_number,
            details=json.dumps(
                {
                    "student_id": student_info["id"],
                    "admission_number": student_info["admission_number"],
                    "certificate_type": payload.certificate_type.value,
                    "certificate_number": certificate_number,
                    "verification_hash": verification_hash,
                    "outstanding_balance": float(outstanding),
                    "fee_clearance_status": cert_ctx["fee_clearance"]["status"],
                    "force_override": bool(payload.force_override),
                    "override_reason": override_reason_clean,
                    "purpose_or_reason": payload.purpose_or_reason,
                }
            ),
            ip_address=get_client_ip(request),
            created_at=now_utc,
            updated_at=now_utc,
        )
    )
    await session.commit()

    return {
        "success": True,
        "data": _serialize_certificate_response(
            cert_ctx,
            preview_only=False,
            certificate_number=certificate_number,
            issued_at=now_utc,
            verification_hash=verification_hash,
            extra={
                "tc_fee_clearance_ok": outstanding == Decimal("0.00") or payload.force_override,
                "override_applied": bool(payload.force_override and outstanding > Decimal("0.00")),
                "override_reason": override_reason_clean,
                "conduct_and_character": payload.conduct_and_character,
                "date_of_leaving": (
                    payload.date_of_leaving.isoformat()
                    if payload.date_of_leaving
                    else now_utc.date().isoformat()
                ),
                "reason_for_leaving": payload.reason_for_leaving,
                "purpose_or_reason": payload.purpose_or_reason,
            },
        ),
    }
