import csv
from datetime import datetime, timedelta, timezone
import hashlib
import io
from typing import Any, Dict, List, Optional, Tuple
import uuid

from fastapi import HTTPException, status
from pydantic import EmailStr, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.storage import build_tenant_storage_key, put_object_bytes
from app.core.tenant_context import current_tenant_ctx
from app.models.teacher_lifecycle import (
    ImportJobStatus,
    ImportRowStatus,
    TeacherImportJob,
    TeacherImportRow,
)
from app.models.user import User
from app.schemas.teacher_enrollment import (
    TeacherEnrollmentCreate,
    TeacherImportCommitRequest,
    TeacherImportJobResponse,
    TeacherImportRowResponse,
)
from app.services.audit import record_audit_log
from app.services.geography import GeographyService
from app.services.teacher_enrollment import TeacherEnrollmentService


MAX_IMPORT_ROWS = 500


class TeacherImportService:
    @staticmethod
    async def create_dry_run_job(
        session: AsyncSession,
        school_id: str,
        csv_content: str,
        actor_user_id: str,
    ) -> Tuple[TeacherImportJobResponse, List[TeacherImportRowResponse]]:
        reader = list(csv.DictReader(io.StringIO(csv_content)))
        if len(reader) > MAX_IMPORT_ROWS:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"CSV row count ({len(reader)}) exceeds maximum limit of {MAX_IMPORT_ROWS} rows per import batch.",
            )

        # Calculate SHA256 checksum
        checksum = hashlib.sha256(csv_content.encode("utf-8")).hexdigest()
        expires_at = datetime.now(timezone.utc) + timedelta(hours=24)

        job_id = f"imp-{uuid.uuid4().hex[:16]}"
        storage_tenant_scope = current_tenant_ctx.get() or school_id
        object_key = build_tenant_storage_key(
            tenant_id=storage_tenant_scope,
            academic_year_id="global",
            category="csv_imports",
            filename=f"{job_id}.csv",
            file_uuid=job_id,
        )
        put_object_bytes(object_key, csv_content.encode("utf-8"))
        job = TeacherImportJob(
            id=job_id,
            school_id=school_id,
            created_by_user_id=actor_user_id,
            file_object_key=object_key,
            file_checksum=checksum,
            job_status=ImportJobStatus.PREVIEW_READY.value,
            total_rows=0,
            valid_rows=0,
            invalid_rows=0,
            committed_rows=0,
            failed_rows=0,
            expires_at=expires_at,
        )
        session.add(job)
        await session.flush()

        row_num = 1
        seen_emails_in_file = set()
        row_responses = []

        valid_count = 0
        invalid_count = 0

        for row in reader:
            row_num += 1
            errors = {}
            given_name = row.get("given_name", "").strip()
            email = row.get("email", "").strip().lower()
            state_code = row.get("state_code", "").strip().upper()
            district_code = row.get("district_code", "").strip().upper()
            emp_type = row.get("employment_type", "PERMANENT").strip().upper()
            joining_date_str = row.get("joining_date", "").strip()

            if not given_name:
                errors["given_name"] = ["Given name is required."]
            if not email:
                errors["email"] = ["Email address is required."]
            elif "@" not in email:
                errors["email"] = ["Enter a valid email address."]

            if not GeographyService.is_valid_state(state_code):
                errors["state_code"] = [f"Invalid Indian State/UT code '{state_code}'."]
            elif not GeographyService.is_valid_district(state_code, district_code):
                errors["district_code"] = [f"District '{district_code}' does not belong to State '{state_code}'."]

            joining_date = None
            try:
                joining_date = datetime.strptime(joining_date_str, "%Y-%m-%d").date()
            except Exception:
                errors["joining_date"] = ["Joining date must be in YYYY-MM-DD format."]

            # In-file duplicate check
            row_status = ImportRowStatus.VALID.value
            if email in seen_emails_in_file:
                row_status = ImportRowStatus.DUPLICATE.value
                errors["email"] = [f"Duplicate email '{email}' in import file."]
            else:
                seen_emails_in_file.add(email)

            if errors:
                row_status = ImportRowStatus.INVALID.value if row_status != ImportRowStatus.DUPLICATE.value else row_status
                invalid_count += 1
            else:
                valid_count += 1

            normalized_payload = {
                "given_name": given_name,
                "family_name": row.get("family_name", "").strip() or None,
                "display_name": row.get("display_name", "").strip() or None,
                "email": email,
                "phone": row.get("phone", "").strip() or None,
                "state_code": state_code,
                "district_code": district_code,
                "designation": row.get("designation", "").strip() or "Teacher",
                "department": row.get("department", "").strip() or None,
                "employment_type": emp_type,
                "specialization": row.get("specialization", "").strip() or None,
                "joining_date": joining_date_str,
            }

            import_row = TeacherImportRow(
                id=f"imr-{uuid.uuid4().hex[:16]}",
                school_id=school_id,
                import_job_id=job.id,
                row_number=row_num,
                normalized_payload=normalized_payload,
                row_status=row_status,
                error_codes=errors if errors else None,
            )
            session.add(import_row)
            row_responses.append(
                TeacherImportRowResponse(
                    id=import_row.id,
                    row_number=row_num,
                    row_status=row_status,
                    normalized_payload=normalized_payload,
                    error_codes=errors if errors else None,
                )
            )

        job.total_rows = row_num - 1
        job.valid_rows = valid_count
        job.invalid_rows = invalid_count
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="TEACHER_IMPORT_VALIDATED",
            target_type="teacher_import_job",
            target_id=job.id,
            details={"total": job.total_rows, "valid": valid_count, "invalid": invalid_count},
        )

        return TeacherImportJobResponse.model_validate(job), row_responses

    @staticmethod
    async def commit_job(
        session: AsyncSession,
        school_id: str,
        job_id: str,
        payload: TeacherImportCommitRequest,
        actor_user_id: str,
    ) -> TeacherImportJobResponse:
        job = await session.scalar(
            select(TeacherImportJob).where(
                TeacherImportJob.id == job_id,
                TeacherImportJob.school_id == school_id,
            )
        )
        if not job:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import job not found.")

        # Check preview checksum & expiry (TR30, AT-28)
        if job.file_checksum != payload.preview_checksum:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Preview checksum mismatch. The import preview has changed.",
            )
        if datetime.now(timezone.utc) > job.expires_at:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Import preview has expired. Please upload and dry-run again.",
            )

        rows = (
            await session.execute(
                select(TeacherImportRow).where(
                    TeacherImportRow.import_job_id == job.id,
                    TeacherImportRow.row_status == ImportRowStatus.VALID.value,
                )
            )
        ).scalars().all()

        if len(rows) > MAX_IMPORT_ROWS:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Import job contains {len(rows)} valid rows, exceeding maximum limit of {MAX_IMPORT_ROWS}.",
            )

        committed = 0
        failed = 0

        for r in rows:
            data = r.normalized_payload
            try:
                enroll_dto = TeacherEnrollmentCreate(
                    given_name=data["given_name"],
                    family_name=data.get("family_name"),
                    display_name=data.get("display_name"),
                    email=data["email"],
                    phone=data.get("phone"),
                    state_code=data["state_code"],
                    district_code=data["district_code"],
                    designation=data.get("designation") or "Teacher",
                    department=data.get("department"),
                    employment_type=data.get("employment_type") or "PERMANENT",
                    specialization=data.get("specialization"),
                    joining_date=datetime.strptime(data["joining_date"], "%Y-%m-%d").date(),
                )
                emp_resp, _ = await TeacherEnrollmentService.create_employment(
                    session=session,
                    school_id=school_id,
                    payload=enroll_dto,
                    actor_user_id=actor_user_id,
                )
                r.row_status = ImportRowStatus.COMMITTED.value
                r.created_employment_id = emp_resp.id
                committed += 1
            except HTTPException as he:
                if he.status_code == status.HTTP_403_FORBIDDEN:
                    raise
                r.row_status = ImportRowStatus.FAILED.value
                r.error_codes = {"commit_error": [str(he.detail)]}
                failed += 1
            except Exception as e:
                r.row_status = ImportRowStatus.FAILED.value
                r.error_codes = {"commit_error": [str(e)]}
                failed += 1

        job.committed_rows = committed
        job.failed_rows = failed
        job.job_status = (
            ImportJobStatus.COMPLETED.value
            if failed == 0
            else ImportJobStatus.COMPLETED_WITH_ERRORS.value
        )
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="TEACHER_IMPORT_COMMITTED",
            target_type="teacher_import_job",
            target_id=job.id,
            details={"committed": committed, "failed": failed},
        )

        return TeacherImportJobResponse.model_validate(job)
