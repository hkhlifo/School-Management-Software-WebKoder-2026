from datetime import datetime, timezone
from typing import List, Optional
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.academic import Class, Section, Subject
from app.models.principal import (
    ClassTeacherAssignment,
    SubjectTeacherAssignment,
    TimetableSlot,
)
from app.models.teacher_lifecycle import (
    EmploymentStatus,
    HandoverResolutionStatus,
    HandoverStatus,
    SchoolMembership,
    TeacherEmployment,
    TeacherHandoverCase,
    TeacherHandoverItem,
)
from app.models.user import User
from app.schemas.teacher_enrollment import (
    TeacherHandoverCaseResponse,
    TeacherHandoverCompleteRequest,
    TeacherHandoverInitiateRequest,
    TeacherHandoverItemResolveRequest,
    TeacherHandoverItemResponse,
)
from app.services.audit import record_audit_log


class TeacherHandoverService:
    @staticmethod
    async def initiate_handover(
        session: AsyncSession,
        school_id: str,
        employment_id: str,
        payload: TeacherHandoverInitiateRequest,
        actor_user_id: Optional[str],
    ) -> TeacherHandoverCaseResponse:
        emp = await session.scalar(
            select(TeacherEmployment).where(
                TeacherEmployment.id == employment_id,
                TeacherEmployment.school_id == school_id,
            )
        )
        if not emp:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employment not found.")

        # Terminal state guard: cannot initiate handover for already archived employment
        if emp.employment_status == EmploymentStatus.ARCHIVED.value or (emp.employment_status or "").upper() == "ARCHIVED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot initiate handover for an already archived employment.",
            )

        # Check existing open case
        existing_case = await session.scalar(
            select(TeacherHandoverCase).where(
                TeacherHandoverCase.teacher_employment_id == emp.id,
                TeacherHandoverCase.handover_status.in_(["OPEN", "IN_PROGRESS", "BLOCKED"]),
            )
        )
        if existing_case:
            case = existing_case
        else:
            case_id = f"hnd-{uuid.uuid4().hex[:16]}"
            case = TeacherHandoverCase(
                id=case_id,
                school_id=school_id,
                teacher_employment_id=emp.id,
                initiated_by_user_id=actor_user_id or emp.user_id,
                effective_date=payload.effective_date,
                handover_status=HandoverStatus.IN_PROGRESS.value,
                reason=payload.reason,
            )
            session.add(case)
            await session.flush()

            # Scan academic dependencies (TR14, TR15, AT-21)
            # Find legacy teacher_profile id
            prof_res = await session.execute(
                text("SELECT id FROM teacher_profiles WHERE user_id = :uid OR employment_id = :eid"),
                {"uid": emp.user_id, "eid": emp.id},
            )
            prof_ids = [r[0] for r in prof_res.fetchall()]

            # 1. Scan active ClassTeacherAssignment
            target_tids = [str(x) for x in [emp.user_id, emp.id] + prof_ids if x]
            cta_stmt = (
                select(ClassTeacherAssignment, Class, Section)
                .join(Section, ClassTeacherAssignment.section_id == Section.id)
                .join(Class, Section.class_id == Class.id)
                .where(
                    ClassTeacherAssignment.school_id == school_id,
                    ClassTeacherAssignment.teacher_id.in_(target_tids),
                )
            )
            cta_rows = (await session.execute(cta_stmt)).all()
            for cta, c_obj, s_obj in cta_rows:
                session.add(
                    TeacherHandoverItem(
                        id=f"hni-{uuid.uuid4().hex[:16]}",
                        school_id=school_id,
                        handover_case_id=case.id,
                        dependency_type="CLASS_TEACHER",
                        source_record_id=cta.id,
                        title=f"Class Teacher: {c_obj.name} - {s_obj.name}",
                        description=f"Homeroom Class Teacher responsibility in {c_obj.name} Section {s_obj.name}",
                        resolution_status=HandoverResolutionStatus.PENDING.value,
                    )
                )

            # 2. Scan active SubjectTeacherAssignment
            sta_stmt = (
                select(SubjectTeacherAssignment, Class, Section, Subject)
                .join(Section, SubjectTeacherAssignment.section_id == Section.id)
                .join(Class, Section.class_id == Class.id)
                .join(Subject, SubjectTeacherAssignment.offering_id == Subject.id)
                .where(
                    SubjectTeacherAssignment.school_id == school_id,
                    SubjectTeacherAssignment.teacher_id.in_(target_tids),
                )
            )
            sta_rows = (await session.execute(sta_stmt)).all()
            for sta, c_obj, s_obj, sub_obj in sta_rows:
                session.add(
                    TeacherHandoverItem(
                        id=f"hni-{uuid.uuid4().hex[:16]}",
                        school_id=school_id,
                        handover_case_id=case.id,
                        dependency_type="SUBJECT_TEACHER",
                        source_record_id=sta.id,
                        title=f"Subject Teacher: {c_obj.name} - {s_obj.name} ({sub_obj.name})",
                        description=f"Subject teaching allocation in {c_obj.name} Section {s_obj.name} for {sub_obj.name}",
                        resolution_status=HandoverResolutionStatus.PENDING.value,
                    )
                )

            # 3. Scan active TimetableSlot
            tts_stmt = select(TimetableSlot).where(
                TimetableSlot.school_id == school_id,
                TimetableSlot.teacher_id.in_(target_tids),
            )
            tts_rows = (await session.execute(tts_stmt)).scalars().all()
            for tts in tts_rows:
                session.add(
                    TeacherHandoverItem(
                        id=f"hni-{uuid.uuid4().hex[:16]}",
                        school_id=school_id,
                        handover_case_id=case.id,
                        dependency_type="TIMETABLE_SLOT",
                        source_record_id=tts.id,
                        title=f"Timetable Slot: Day {tts.day_of_week} Period {tts.period_number}",
                        description="Timetable teaching slot allocation",
                        resolution_status=HandoverResolutionStatus.PENDING.value,
                    )
                )

            if prof_ids:
                # 4. Scan legacy teacher_assignments
                try:
                    assignments = await session.execute(
                        text("""
                            SELECT ta.id, ta.assignment_type, c.name as class_name, s.name as sec_name, sub.name as sub_name
                            FROM teacher_assignments ta
                            JOIN classes c ON ta.class_id = c.id
                            JOIN sections s ON ta.section_id = s.id
                            LEFT JOIN subjects sub ON ta.subject_id = sub.id
                            WHERE ta.teacher_id = ANY(:pids)
                        """),
                        {"pids": prof_ids},
                    )
                    for a_id, a_type, c_name, s_name, sub_name in assignments.fetchall():
                        item_title = f"{a_type}: {c_name} - {s_name}" + (f" ({sub_name})" if sub_name else "")
                        session.add(
                            TeacherHandoverItem(
                                id=f"hni-{uuid.uuid4().hex[:16]}",
                                school_id=school_id,
                                handover_case_id=case.id,
                                dependency_type=a_type,
                                source_record_id=a_id,
                                title=item_title,
                                description=f"Academic teaching allocation in {c_name} Section {s_name}",
                                resolution_status=HandoverResolutionStatus.PENDING.value,
                            )
                        )
                except Exception:
                    pass

                # 5. Scan academic projects mentoring
                try:
                    projects = await session.execute(
                        text("SELECT id, project_title FROM academic_projects WHERE mentor_teacher_id = ANY(:pids)"),
                        {"pids": prof_ids},
                    )
                    for p_id, p_title in projects.fetchall():
                        session.add(
                            TeacherHandoverItem(
                                id=f"hni-{uuid.uuid4().hex[:16]}",
                                school_id=school_id,
                                handover_case_id=case.id,
                                dependency_type="PROJECT_MENTOR",
                                source_record_id=p_id,
                                title=f"Project Mentorship: {p_title}",
                                description="Student project mentorship responsibility",
                                resolution_status=HandoverResolutionStatus.PENDING.value,
                            )
                        )
                except Exception:
                    pass

            emp.employment_status = EmploymentStatus.HANDOVER_PENDING.value
            emp.separation_effective_date = payload.effective_date
            await session.flush()

            await record_audit_log(
                session=session,
                actor_user_id=actor_user_id,
                action="TEACHER_HANDOVER_STARTED",
                target_type="teacher_handover_case",
                target_id=case.id,
                details={"employment_id": emp.id, "reason": payload.reason},
            )

        # Load items
        items = (
            await session.execute(
                select(TeacherHandoverItem).where(TeacherHandoverItem.handover_case_id == case.id)
            )
        ).scalars().all()

        return TeacherHandoverCaseResponse(
            id=case.id,
            teacher_employment_id=case.teacher_employment_id,
            initiated_by_user_id=case.initiated_by_user_id,
            effective_date=case.effective_date,
            handover_status=case.handover_status,
            reason=case.reason,
            completed_at=case.completed_at,
            items=[TeacherHandoverItemResponse.model_validate(i) for i in items],
        )

    @staticmethod
    async def resolve_item(
        session: AsyncSession,
        school_id: str,
        case_id: str,
        item_id: str,
        payload: TeacherHandoverItemResolveRequest,
        actor_user_id: Optional[str],
    ) -> TeacherHandoverItemResponse:
        item = await session.scalar(
            select(TeacherHandoverItem).where(
                TeacherHandoverItem.id == item_id,
                TeacherHandoverItem.handover_case_id == case_id,
                TeacherHandoverItem.school_id == school_id,
            )
        )
        if not item:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Handover item not found.")

        item.resolution_status = payload.resolution_status.value
        item.replacement_membership_id = payload.replacement_membership_id
        item.resolution_note = payload.resolution_note
        item.resolved_by_user_id = actor_user_id
        item.resolved_at = datetime.now(timezone.utc)

        # If reassigned, validate replacement_membership_id and update active/legacy allocations
        if payload.resolution_status == HandoverResolutionStatus.REASSIGNED:
            if not payload.replacement_membership_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Replacement membership ID is required when resolution status is REASSIGNED.",
                )
            rep_mem = await session.get(SchoolMembership, payload.replacement_membership_id)
            if not rep_mem or rep_mem.school_id != school_id or (rep_mem.status or "").upper() != "ACTIVE":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Replacement teacher membership not found or not active in this school.",
                )

            # Reassign allocation in active tables
            if item.dependency_type == "CLASS_TEACHER":
                cta = await session.get(ClassTeacherAssignment, item.source_record_id)
                if cta:
                    cta.teacher_id = rep_mem.user_id
            elif item.dependency_type == "SUBJECT_TEACHER":
                sta = await session.get(SubjectTeacherAssignment, item.source_record_id)
                if sta:
                    sta.teacher_id = rep_mem.user_id
            elif item.dependency_type == "TIMETABLE_SLOT":
                tts = await session.get(TimetableSlot, item.source_record_id)
                if tts:
                    tts.teacher_id = rep_mem.user_id

            # Update legacy table if present
            rep_prof = await session.scalar(
                text("SELECT id FROM teacher_profiles WHERE user_id = :uid"),
                {"uid": rep_mem.user_id},
            )
            if rep_prof and item.dependency_type in ["CLASS_TEACHER", "SUBJECT_TEACHER"]:
                try:
                    await session.execute(
                        text("UPDATE teacher_assignments SET teacher_id = :new_tid WHERE id = :aid"),
                        {"new_tid": rep_prof, "aid": item.source_record_id},
                    )
                except Exception:
                    pass

        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="TEACHER_HANDOVER_ITEM_RESOLVED",
            target_type="teacher_handover_item",
            target_id=item.id,
            details={"case_id": case_id, "resolution": payload.resolution_status.value},
        )

        return TeacherHandoverItemResponse.model_validate(item)

    @staticmethod
    async def complete_handover(
        session: AsyncSession,
        school_id: str,
        case_id: str,
        payload: TeacherHandoverCompleteRequest,
        actor_user_id: Optional[str],
    ) -> TeacherHandoverCaseResponse:
        case = await session.scalar(
            select(TeacherHandoverCase).where(
                TeacherHandoverCase.id == case_id,
                TeacherHandoverCase.school_id == school_id,
            )
        )
        if not case:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Handover case not found.")

        # Check pending items (TR14, AT-21)
        pending_cnt = await session.scalar(
            select(func.count(TeacherHandoverItem.id)).where(
                TeacherHandoverItem.handover_case_id == case.id,
                TeacherHandoverItem.resolution_status == HandoverResolutionStatus.PENDING.value,
            )
        )
        if pending_cnt and pending_cnt > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Teacher separation is pending academic handover: {pending_cnt} academic responsibility item(s) are unresolved.",
            )

        now = datetime.now(timezone.utc)
        case.handover_status = HandoverStatus.COMPLETED.value
        case.completed_by_user_id = actor_user_id
        case.completed_at = now

        # Archive teacher employment (TR13, TR15, AT-22)
        emp = await session.get(TeacherEmployment, case.teacher_employment_id)
        if emp:
            emp.employment_status = EmploymentStatus.ARCHIVED.value
            emp.archived_at = now
            emp.archive_reason = payload.reason
            emp.row_version += 1

            # Deactivate SchoolMembership and User, revoking active sessions
            if emp.user_id:
                user_obj = await session.get(User, emp.user_id)
                if user_obj:
                    user_obj.is_active = False
                    user_obj.account_status = "SUSPENDED"
                    user_obj.credential_version = (user_obj.credential_version or 1) + 1

                stmt_mem = select(SchoolMembership).where(
                    SchoolMembership.user_id == emp.user_id,
                    SchoolMembership.school_id == school_id,
                )
                mems = (await session.execute(stmt_mem)).scalars().all()
                for m in mems:
                    m.status = "ARCHIVED"

        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="TEACHER_HANDOVER_COMPLETED",
            target_type="teacher_handover_case",
            target_id=case.id,
            details={"employment_id": emp.id if emp else None, "archived": True},
        )

        items = (
            await session.execute(
                select(TeacherHandoverItem).where(TeacherHandoverItem.handover_case_id == case.id)
            )
        ).scalars().all()

        return TeacherHandoverCaseResponse(
            id=case.id,
            teacher_employment_id=case.teacher_employment_id,
            initiated_by_user_id=case.initiated_by_user_id,
            effective_date=case.effective_date,
            handover_status=case.handover_status,
            reason=case.reason,
            completed_at=case.completed_at,
            items=[TeacherHandoverItemResponse.model_validate(i) for i in items],
        )
