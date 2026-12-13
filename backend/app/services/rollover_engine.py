from datetime import date, datetime, timezone
import uuid
from typing import Dict, List, Optional
from fastapi import HTTPException, status
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.academic import AcademicYear, Class, Section
from app.models.student_lifecycle import (
    EnrollmentStatus,
    PromotionItemStatus,
    PromotionOutcome,
    PromotionRun,
    PromotionRunItem,
    PromotionRunStatus,
    StreamProgressionRule,
    StudentEnrollment,
    StudentLifecycleStatus,
    StudentPlacementHistory,
    StudentProfile,
)
from app.schemas.student_enrollment import (
    RolloverPreviewItem,
    RolloverPreviewResponse,
    RolloverRunResponse,
)
from app.services.audit import record_audit_log


class RolloverEngine:
    @staticmethod
    async def generate_preview(
        session: AsyncSession,
        school_id: str,
        source_session_id: str,
        target_session_id: str,
        retention_student_ids: Optional[List[str]] = None,
    ) -> RolloverPreviewResponse:
        retention_set = set(retention_student_ids or [])

        # Fetch session info
        src_res = await session.execute(select(AcademicYear).where(AcademicYear.id == source_session_id))
        src_ay = src_res.scalar_one_or_none()
        tgt_res = await session.execute(select(AcademicYear).where(AcademicYear.id == target_session_id))
        tgt_ay = tgt_res.scalar_one_or_none()
        if not src_ay or not tgt_ay:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source or target academic session not found.")

        # Load active enrollments in source session
        stmt = (
            select(StudentEnrollment)
            .where(
                StudentEnrollment.school_id == school_id,
                StudentEnrollment.academic_year_id == source_session_id,
                StudentEnrollment.status == "ACTIVE",
            )
            .order_by(StudentEnrollment.class_id)
        )
        res = await session.execute(stmt)
        enrollments = res.scalars().all()

        preview_items: List[RolloverPreviewItem] = []
        promoted = 0
        retained = 0
        passed_out = 0
        blocked = 0

        for enr in enrollments:
            student = enr.student
            if not student:
                continue

            # Check if student is explicitly retained
            if student.id in retention_set:
                # Retained in same class
                retained += 1
                preview_items.append(
                    RolloverPreviewItem(
                        student_id=student.id,
                        admission_number=student.admission_number,
                        full_name=student.full_name or "Student",
                        current_class_name=enr.class_entity.name if enr.class_entity else "Class",
                        current_stream_name=enr.stream.name if enr.stream else None,
                        current_section_name=enr.section.name if enr.section else "Section",
                        outcome=PromotionOutcome.RETAIN,
                        target_class_id=enr.class_id,
                        target_class_name=enr.class_entity.name if enr.class_entity else "Class",
                        target_section_id=enr.section_id,
                        target_section_name=enr.section.name if enr.section else "Section",
                        is_blocked=False,
                    )
                )
                continue

            # Check progression rule
            rule_stmt = (
                select(StreamProgressionRule)
                .where(
                    StreamProgressionRule.school_id == school_id,
                    StreamProgressionRule.source_class_id == enr.class_id,
                )
            )
            if enr.stream_id:
                rule_stmt = rule_stmt.where(
                    (StreamProgressionRule.stream_id == enr.stream_id) | (StreamProgressionRule.stream_id.is_(None))
                ).order_by(StreamProgressionRule.stream_id.desc().nullslast())

            rule_res = await session.execute(rule_stmt)
            rule = rule_res.scalars().first()

            if not rule:
                # Missing mapping
                blocked += 1
                preview_items.append(
                    RolloverPreviewItem(
                        student_id=student.id,
                        admission_number=student.admission_number,
                        full_name=student.full_name or "Student",
                        current_class_name=enr.class_entity.name if enr.class_entity else "Class",
                        current_stream_name=enr.stream.name if enr.stream else None,
                        current_section_name=enr.section.name if enr.section else "Section",
                        outcome=PromotionOutcome.BLOCKED,
                        is_blocked=True,
                        block_reason=f"No progression rule defined for {enr.class_entity.name if enr.class_entity else 'class'}.",
                    )
                )
                continue

            if rule.is_final_class:
                # Passed out!
                passed_out += 1
                preview_items.append(
                    RolloverPreviewItem(
                        student_id=student.id,
                        admission_number=student.admission_number,
                        full_name=student.full_name or "Student",
                        current_class_name=enr.class_entity.name if enr.class_entity else "Class",
                        current_stream_name=enr.stream.name if enr.stream else None,
                        current_section_name=enr.section.name if enr.section else "Section",
                        outcome=PromotionOutcome.PASSED_OUT,
                        is_blocked=False,
                    )
                )
            else:
                # Promote to target class
                target_cls = rule.target_class
                promoted += 1
                preview_items.append(
                    RolloverPreviewItem(
                        student_id=student.id,
                        admission_number=student.admission_number,
                        full_name=student.full_name or "Student",
                        current_class_name=enr.class_entity.name if enr.class_entity else "Class",
                        current_stream_name=enr.stream.name if enr.stream else None,
                        current_section_name=enr.section.name if enr.section else "Section",
                        outcome=PromotionOutcome.PROMOTE,
                        target_class_id=rule.target_class_id,
                        target_class_name=target_cls.name if target_cls else "Next Class",
                        is_blocked=False,
                    )
                )

        return RolloverPreviewResponse(
            source_session_id=src_ay.id,
            source_session_name=src_ay.name,
            target_session_id=tgt_ay.id,
            target_session_name=tgt_ay.name,
            total_candidates=len(preview_items),
            promoted_count=promoted,
            retained_count=retained,
            passed_out_count=passed_out,
            blocked_count=blocked,
            items=preview_items,
        )

    @staticmethod
    async def execute_rollover(
        session: AsyncSession,
        school_id: str,
        source_session_id: str,
        target_session_id: str,
        idempotency_key: str,
        actor_user_id: str,
        retention_student_ids: Optional[List[str]] = None,
    ) -> RolloverRunResponse:
        # Check if already executed
        existing_run_res = await session.execute(
            select(PromotionRun).where(
                PromotionRun.school_id == school_id,
                PromotionRun.idempotency_key == idempotency_key,
            )
        )
        existing_run = existing_run_res.scalar_one_or_none()
        if existing_run:
            summary = existing_run.summary_json or {}
            return RolloverRunResponse(
                run_id=existing_run.id,
                source_session_id=existing_run.source_session_id,
                target_session_id=existing_run.target_session_id,
                run_status=existing_run.run_status,
                total_processed=summary.get("total_processed", 0),
                promoted_count=summary.get("promoted_count", 0),
                retained_count=summary.get("retained_count", 0),
                passed_out_count=summary.get("passed_out_count", 0),
                failed_count=summary.get("failed_count", 0),
                completed_at=existing_run.completed_at,
            )

        # Generate preview
        preview = await RolloverEngine.generate_preview(
            session=session,
            school_id=school_id,
            source_session_id=source_session_id,
            target_session_id=target_session_id,
            retention_student_ids=retention_student_ids,
        )

        run = PromotionRun(
            school_id=school_id,
            source_session_id=source_session_id,
            target_session_id=target_session_id,
            run_status=PromotionRunStatus.RUNNING,
            idempotency_key=idempotency_key,
            started_by=actor_user_id,
        )
        session.add(run)
        await session.flush()

        promoted_cnt = 0
        retained_cnt = 0
        passed_out_cnt = 0
        failed_cnt = 0

        # Execute items
        for item in preview.items:
            # Source enrollment
            src_enr = await session.scalar(
                select(StudentEnrollment).where(
                    StudentEnrollment.student_id == item.student_id,
                    StudentEnrollment.academic_year_id == source_session_id,
                    StudentEnrollment.status == "ACTIVE",
                )
            )
            if not src_enr:
                continue

            target_sec_id = None
            if item.outcome in [PromotionOutcome.PROMOTE, PromotionOutcome.RETAIN]:
                target_cls_id = item.target_class_id or src_enr.class_id
                # Find available section in target class
                sec = await session.scalar(
                    select(Section).where(
                        Section.school_id == school_id,
                        Section.class_id == target_cls_id,
                        Section.is_active == True,
                    ).order_by(Section.name).limit(1)
                )
                if sec:
                    target_sec_id = sec.id
                else:
                    item.is_blocked = True
                    item.block_reason = "No active section in target class"

            run_item = PromotionRunItem(
                school_id=school_id,
                promotion_run_id=run.id,
                student_id=item.student_id,
                source_enrollment_id=src_enr.id,
                outcome=item.outcome,
                item_status=PromotionItemStatus.PROCESSING if not item.is_blocked else PromotionItemStatus.FAILED,
                target_class_id=item.target_class_id,
                target_section_id=target_sec_id,
                error_code="BLOCKED" if item.is_blocked else None,
                error_detail=item.block_reason,
            )
            session.add(run_item)
            await session.flush()

            if item.is_blocked:
                failed_cnt += 1
                continue

            if item.outcome == PromotionOutcome.PASSED_OUT:
                # Mark student profile passed-out / alumni
                prof = await session.get(StudentProfile, item.student_id)
                if prof:
                    prof.lifecycle_status = StudentLifecycleStatus.PASSED_OUT
                    prof.is_graduated = True
                    prof.graduated_at = str(date.today())
                    prof.row_version += 1

                src_enr.status = "PASSED_OUT"
                src_enr.enrollment_status = EnrollmentStatus.PASSED_OUT
                passed_out_cnt += 1
                run_item.item_status = PromotionItemStatus.COMPLETED

            elif item.outcome in [PromotionOutcome.PROMOTE, PromotionOutcome.RETAIN]:
                # Guard against duplicate target enrollment
                existing_tgt = await session.scalar(
                    select(StudentEnrollment).where(
                        StudentEnrollment.student_id == item.student_id,
                        StudentEnrollment.academic_year_id == target_session_id,
                    )
                )
                if existing_tgt:
                    run_item.item_status = PromotionItemStatus.COMPLETED
                    run_item.target_enrollment_id = existing_tgt.id
                    continue

                target_cls_id = item.target_class_id or src_enr.class_id
                target_enr = StudentEnrollment(
                    school_id=school_id,
                    student_id=item.student_id,
                    academic_year_id=target_session_id,
                    class_id=target_cls_id,
                    stream_id=src_enr.stream_id,
                    section_id=target_sec_id or src_enr.section_id,
                    status="ACTIVE",
                    enrollment_status=EnrollmentStatus.ACTIVE,
                    effective_from=date.today(),
                )
                session.add(target_enr)
                await session.flush()

                # Placement history
                new_plh = StudentPlacementHistory(
                    school_id=school_id,
                    enrollment_id=target_enr.id,
                    student_id=item.student_id,
                    academic_year_id=target_session_id,
                    class_id=target_cls_id,
                    stream_id=src_enr.stream_id,
                    section_id=target_sec_id or src_enr.section_id,
                    change_reason="Academic session rollover promotion" if item.outcome == PromotionOutcome.PROMOTE else "Retention in class",
                    changed_by=actor_user_id,
                )
                session.add(new_plh)

                # Close source enrollment
                src_enr.status = "PROMOTED" if item.outcome == PromotionOutcome.PROMOTE else "RETAINED"
                src_enr.enrollment_status = EnrollmentStatus.PROMOTED if item.outcome == PromotionOutcome.PROMOTE else EnrollmentStatus.RETAINED
                src_enr.effective_to = date.today()

                run_item.target_enrollment_id = target_enr.id
                run_item.item_status = PromotionItemStatus.COMPLETED

                if item.outcome == PromotionOutcome.PROMOTE:
                    promoted_cnt += 1
                else:
                    retained_cnt += 1

        run.run_status = PromotionRunStatus.COMPLETED if failed_cnt == 0 else PromotionRunStatus.PARTIAL
        run.completed_at = datetime.now(timezone.utc)
        run.summary_json = {
            "total_processed": len(preview.items),
            "promoted_count": promoted_cnt,
            "retained_count": retained_cnt,
            "passed_out_count": passed_out_cnt,
            "failed_count": failed_cnt,
        }
        await session.flush()

        # Audit
        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_session.rollover_completed",
            target_type="promotion_run",
            target_id=run.id,
            details=run.summary_json,
        )

        return RolloverRunResponse(
            run_id=run.id,
            source_session_id=source_session_id,
            target_session_id=target_session_id,
            run_status=run.run_status,
            total_processed=len(preview.items),
            promoted_count=promoted_cnt,
            retained_count=retained_cnt,
            passed_out_count=passed_out_cnt,
            failed_count=failed_cnt,
            completed_at=run.completed_at,
        )
