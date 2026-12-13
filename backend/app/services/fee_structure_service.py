from datetime import datetime, timezone
from decimal import Decimal
import json
import uuid
from typing import List, Optional, Tuple
from fastapi import HTTPException, status
from sqlalchemy import desc, func, select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.academic import AcademicYear, Class, Section, Stream
from app.models.audit import AuditLog
from app.models.user import User
from app.models.fee_head import FeeHead
from app.models.fee_structure import (
    FeeStructure,
    FeeStructureItem,
    StudentFeeAssignment,
    StudentEnrollmentType,
)
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.schemas.fee_structure import (
    BulkAssignRequest,
    BulkAssignResponse,
    FeeStructureCreate,
    FeeStructureItemResponse,
    FeeStructureResponse,
    FeeStructureUpdate,
)


async def _resolve_actor_id(session: AsyncSession, actor_user_id: Optional[str]) -> Optional[str]:
    if not actor_user_id:
        return None
    exists = await session.scalar(select(User.id).where(User.id == actor_user_id))
    return actor_user_id if exists else None


class FeeStructureService:
    @staticmethod
    async def create_structure(
        session: AsyncSession,
        tenant_id: str,
        data: FeeStructureCreate,
        actor_user_id: Optional[str] = None,
    ) -> FeeStructureResponse:
        # 1. Validate Academic Year
        ay_stmt = select(AcademicYear).where(
            AcademicYear.id == data.academic_year_id,
            AcademicYear.school_id == tenant_id,
        )
        academic_year = (await session.execute(ay_stmt)).scalars().first()
        if not academic_year:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Referenced academic year not found",
            )

        # 2. Validate Class
        cls_stmt = select(Class).where(
            Class.id == data.class_id,
            Class.school_id == tenant_id,
        )
        target_class = (await session.execute(cls_stmt)).scalars().first()
        if not target_class:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Referenced class not found",
            )

        # 3. Validate Stream if provided
        stream_name = None
        if data.stream_id:
            st_stmt = select(Stream).where(
                Stream.id == data.stream_id,
                Stream.school_id == tenant_id,
            )
            stream_obj = (await session.execute(st_stmt)).scalars().first()
            if not stream_obj:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Referenced stream not found",
                )
            stream_name = stream_obj.name

        # 4. Validate unique code per version for tenant & year
        existing_stmt = select(FeeStructure).where(
            FeeStructure.tenant_id == tenant_id,
            FeeStructure.academic_year_id == data.academic_year_id,
            FeeStructure.code == data.code,
            FeeStructure.version_number == 1,
        )
        if (await session.execute(existing_stmt)).scalars().first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Fee structure code '{data.code}' already exists for this academic year",
            )

        # 5. Validate fee heads
        head_ids = [item.fee_head_id for item in data.items]
        heads_stmt = select(FeeHead).where(
            FeeHead.id.in_(head_ids),
            FeeHead.tenant_id == tenant_id,
        )
        found_heads = {h.id: h for h in (await session.execute(heads_stmt)).scalars().all()}
        for hid in head_ids:
            if hid not in found_heads:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Referenced fee head ID '{hid}' does not exist for this tenant",
                )

        # 6. Create Structure
        structure = FeeStructure(
            tenant_id=tenant_id,
            academic_year_id=data.academic_year_id,
            class_id=data.class_id,
            stream_id=data.stream_id,
            name=data.name.strip(),
            code=data.code.strip().upper(),
            enrollment_type=data.enrollment_type.value,
            version_number=1,
            is_locked=False,
            is_active=True,
        )
        session.add(structure)
        await session.flush()

        # 7. Create Line Items
        item_responses: List[FeeStructureItemResponse] = []
        total_amount = Decimal("0.00")
        for item in data.items:
            item_id = str(uuid.uuid4())
            fsi = FeeStructureItem(
                id=item_id,
                tenant_id=tenant_id,
                fee_structure_id=structure.id,
                fee_head_id=item.fee_head_id,
                amount=item.amount,
                is_mandatory=item.is_mandatory,
            )
            session.add(fsi)
            total_amount += item.amount
            head_meta = found_heads[item.fee_head_id]
            item_responses.append(
                FeeStructureItemResponse(
                    id=item_id,
                    fee_head_id=fsi.fee_head_id,
                    fee_head_name=head_meta.name,
                    fee_head_code=head_meta.code,
                    frequency_type=head_meta.frequency_type.value if hasattr(head_meta.frequency_type, "value") else str(head_meta.frequency_type),
                    is_refundable=head_meta.is_refundable,
                    amount=fsi.amount,
                    is_mandatory=fsi.is_mandatory,
                )
            )

        await session.flush()

        session.add(
            AuditLog(
                actor_user_id=await _resolve_actor_id(session, actor_user_id),
                action="CREATE_FEE_STRUCTURE",
                target_type="FEE_STRUCTURE",
                target_id=structure.id,
                details=json.dumps({
                    "name": structure.name,
                    "code": structure.code,
                    "class": target_class.name,
                    "total_amount": str(total_amount),
                    "items_count": len(data.items),
                }),
            )
        )

        return FeeStructureResponse(
            id=structure.id,
            tenant_id=structure.tenant_id,
            academic_year_id=structure.academic_year_id,
            academic_year_name=academic_year.name,
            class_id=structure.class_id,
            class_name=target_class.name,
            stream_id=structure.stream_id,
            stream_name=stream_name,
            name=structure.name,
            code=structure.code,
            enrollment_type=StudentEnrollmentType(structure.enrollment_type),
            version_number=structure.version_number,
            is_locked=structure.is_locked,
            is_active=structure.is_active,
            total_annual_amount=total_amount,
            items_count=len(item_responses),
            assigned_students_count=0,
            items=item_responses,
            created_at=structure.created_at,
            updated_at=structure.updated_at,
        )

    @staticmethod
    async def list_structures(
        session: AsyncSession,
        tenant_id: str,
        academic_year_id: Optional[str] = None,
        class_id: Optional[str] = None,
        is_active: Optional[bool] = None,
        search: Optional[str] = None,
    ) -> Tuple[List[FeeStructureResponse], int]:
        stmt = (
            select(
                FeeStructure,
                AcademicYear.name.label("ay_name"),
                Class.name.label("cls_name"),
                Stream.name.label("st_name"),
            )
            .join(AcademicYear, FeeStructure.academic_year_id == AcademicYear.id)
            .join(Class, FeeStructure.class_id == Class.id)
            .outerjoin(Stream, FeeStructure.stream_id == Stream.id)
            .where(FeeStructure.tenant_id == tenant_id)
        )

        if academic_year_id:
            stmt = stmt.where(FeeStructure.academic_year_id == academic_year_id)
        if class_id:
            stmt = stmt.where(FeeStructure.class_id == class_id)
        if is_active is not None:
            stmt = stmt.where(FeeStructure.is_active == is_active)
        if search:
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    FeeStructure.name.ilike(term),
                    FeeStructure.code.ilike(term),
                    Class.name.ilike(term),
                )
            )

        stmt = stmt.order_by(Class.order_index if hasattr(Class, "order_index") else Class.name, FeeStructure.name)
        rows = (await session.execute(stmt)).all()

        if not rows:
            return [], 0

        struct_ids = [r[0].id for r in rows]

        # Fetch all items for these structures
        items_stmt = (
            select(FeeStructureItem, FeeHead.name.label("head_name"), FeeHead.code.label("head_code"), FeeHead.frequency_type, FeeHead.is_refundable)
            .join(FeeHead, FeeStructureItem.fee_head_id == FeeHead.id)
            .where(FeeStructureItem.fee_structure_id.in_(struct_ids))
            .order_by(FeeStructureItem.created_at)
        )
        all_items = (await session.execute(items_stmt)).all()
        items_by_struct = {}
        for item, hname, hcode, freq, ref in all_items:
            items_by_struct.setdefault(item.fee_structure_id, []).append(
                FeeStructureItemResponse(
                    id=item.id,
                    fee_head_id=item.fee_head_id,
                    fee_head_name=hname,
                    fee_head_code=hcode,
                    frequency_type=freq.value if hasattr(freq, "value") else str(freq),
                    is_refundable=ref,
                    amount=item.amount,
                    is_mandatory=item.is_mandatory,
                )
            )

        # Count assigned students
        assign_counts = dict(
            (
                await session.execute(
                    select(
                        StudentFeeAssignment.fee_structure_id,
                        func.count(StudentFeeAssignment.id),
                    )
                    .where(StudentFeeAssignment.fee_structure_id.in_(struct_ids))
                    .group_by(StudentFeeAssignment.fee_structure_id)
                )
            ).all()
        )

        results: List[FeeStructureResponse] = []
        for struct, ay_name, cls_name, st_name in rows:
            st_items = items_by_struct.get(struct.id, [])
            total_amt = sum((it.amount for it in st_items), Decimal("0.00"))
            results.append(
                FeeStructureResponse(
                    id=struct.id,
                    tenant_id=struct.tenant_id,
                    academic_year_id=struct.academic_year_id,
                    academic_year_name=ay_name,
                    class_id=struct.class_id,
                    class_name=cls_name,
                    stream_id=struct.stream_id,
                    stream_name=st_name,
                    name=struct.name,
                    code=struct.code,
                    enrollment_type=StudentEnrollmentType(struct.enrollment_type),
                    version_number=struct.version_number,
                    is_locked=struct.is_locked,
                    is_active=struct.is_active,
                    total_annual_amount=total_amt,
                    items_count=len(st_items),
                    assigned_students_count=assign_counts.get(struct.id, 0),
                    items=st_items,
                    created_at=struct.created_at,
                    updated_at=struct.updated_at,
                )
            )

        return results, len(results)

    @staticmethod
    async def get_structure_by_id(
        session: AsyncSession,
        tenant_id: str,
        structure_id: str,
    ) -> FeeStructureResponse:
        stmt = (
            select(
                FeeStructure,
                AcademicYear.name.label("ay_name"),
                Class.name.label("cls_name"),
                Stream.name.label("st_name"),
            )
            .join(AcademicYear, FeeStructure.academic_year_id == AcademicYear.id)
            .join(Class, FeeStructure.class_id == Class.id)
            .outerjoin(Stream, FeeStructure.stream_id == Stream.id)
            .where(FeeStructure.id == structure_id, FeeStructure.tenant_id == tenant_id)
        )
        row = (await session.execute(stmt)).first()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Fee structure not found",
            )
        struct, ay_name, cls_name, st_name = row

        items_stmt = (
            select(FeeStructureItem, FeeHead.name.label("head_name"), FeeHead.code.label("head_code"), FeeHead.frequency_type, FeeHead.is_refundable)
            .join(FeeHead, FeeStructureItem.fee_head_id == FeeHead.id)
            .where(FeeStructureItem.fee_structure_id == structure_id)
            .order_by(FeeStructureItem.created_at)
        )
        items_rows = (await session.execute(items_stmt)).all()
        items = [
            FeeStructureItemResponse(
                id=item.id,
                fee_head_id=item.fee_head_id,
                fee_head_name=hname,
                fee_head_code=hcode,
                frequency_type=freq.value if hasattr(freq, "value") else str(freq),
                is_refundable=ref,
                amount=item.amount,
                is_mandatory=item.is_mandatory,
            )
            for item, hname, hcode, freq, ref in items_rows
        ]

        assigned_cnt = (
            await session.scalar(
                select(func.count(StudentFeeAssignment.id)).where(
                    StudentFeeAssignment.fee_structure_id == structure_id
                )
            )
        ) or 0

        total_amt = sum((it.amount for it in items), Decimal("0.00"))

        return FeeStructureResponse(
            id=struct.id,
            tenant_id=struct.tenant_id,
            academic_year_id=struct.academic_year_id,
            academic_year_name=ay_name,
            class_id=struct.class_id,
            class_name=cls_name,
            stream_id=struct.stream_id,
            stream_name=st_name,
            name=struct.name,
            code=struct.code,
            enrollment_type=StudentEnrollmentType(struct.enrollment_type),
            version_number=struct.version_number,
            is_locked=struct.is_locked,
            is_active=struct.is_active,
            total_annual_amount=total_amt,
            items_count=len(items),
            assigned_students_count=assigned_cnt,
            items=items,
            created_at=struct.created_at,
            updated_at=struct.updated_at,
        )

    @staticmethod
    async def update_structure(
        session: AsyncSession,
        tenant_id: str,
        structure_id: str,
        data: FeeStructureUpdate,
        actor_user_id: Optional[str] = None,
    ) -> FeeStructureResponse:
        stmt = select(FeeStructure).where(
            FeeStructure.id == structure_id,
            FeeStructure.tenant_id == tenant_id,
        )
        struct = (await session.execute(stmt)).scalars().first()
        if not struct:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Fee structure not found",
            )

        if struct.is_locked:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot modify a locked fee structure. Create a new version for amendments.",
            )

        if data.name is not None:
            struct.name = data.name.strip()
        if data.code is not None:
            struct.code = data.code.strip().upper()
        if data.academic_year_id is not None:
            ay_check = (
                await session.execute(
                    select(AcademicYear.id).where(
                        AcademicYear.id == data.academic_year_id,
                        AcademicYear.school_id == tenant_id,
                    )
                )
            ).scalar_one_or_none()
            if not ay_check:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referenced academic year not found")
            struct.academic_year_id = data.academic_year_id
        if data.class_id is not None:
            cls_check = (
                await session.execute(
                    select(Class.id).where(
                        Class.id == data.class_id,
                        Class.school_id == tenant_id,
                    )
                )
            ).scalar_one_or_none()
            if not cls_check:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referenced class not found")
            struct.class_id = data.class_id
        if data.stream_id is not None:
            st_check = (
                await session.execute(
                    select(Stream.id).where(
                        Stream.id == data.stream_id,
                        Stream.school_id == tenant_id,
                    )
                )
            ).scalar_one_or_none()
            if not st_check:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referenced stream not found")
            struct.stream_id = data.stream_id
        if data.enrollment_type is not None:
            struct.enrollment_type = data.enrollment_type.value
        if data.is_active is not None:
            struct.is_active = data.is_active

        # Replace items if provided
        if data.items is not None:
            head_ids = [item.fee_head_id for item in data.items]
            if head_ids:
                found_heads = set(
                    (
                        await session.execute(
                            select(FeeHead.id).where(
                                FeeHead.id.in_(head_ids),
                                FeeHead.tenant_id == tenant_id,
                            )
                        )
                    ).scalars().all()
                )
                for hid in head_ids:
                    if hid not in found_heads:
                        raise HTTPException(
                            status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"Referenced fee head ID '{hid}' does not exist for this tenant",
                        )
            # Delete existing items
            del_stmt = select(FeeStructureItem).where(FeeStructureItem.fee_structure_id == structure_id)
            existing_items = (await session.execute(del_stmt)).scalars().all()
            for it in existing_items:
                await session.delete(it)
            await session.flush()

            # Insert new items
            for item in data.items:
                fsi = FeeStructureItem(
                    id=str(uuid.uuid4()),
                    tenant_id=tenant_id,
                    fee_structure_id=structure_id,
                    fee_head_id=item.fee_head_id,
                    amount=item.amount,
                    is_mandatory=item.is_mandatory,
                )
                session.add(fsi)

        struct.updated_at = datetime.now(timezone.utc)
        await session.flush()

        session.add(
            AuditLog(
                actor_user_id=await _resolve_actor_id(session, actor_user_id),
                action="UPDATE_FEE_STRUCTURE",
                target_type="FEE_STRUCTURE",
                target_id=struct.id,
                details=json.dumps({"name": struct.name, "is_active": struct.is_active}),
            )
        )

        return await FeeStructureService.get_structure_by_id(session, tenant_id, structure_id)

    @staticmethod
    async def lock_structure(
        session: AsyncSession,
        tenant_id: str,
        structure_id: str,
        actor_user_id: Optional[str] = None,
    ) -> FeeStructureResponse:
        stmt = select(FeeStructure).where(
            FeeStructure.id == structure_id,
            FeeStructure.tenant_id == tenant_id,
        )
        struct = (await session.execute(stmt)).scalars().first()
        if not struct:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Fee structure not found",
            )

        struct.is_locked = True
        struct.updated_at = datetime.now(timezone.utc)
        await session.flush()

        session.add(
            AuditLog(
                actor_user_id=await _resolve_actor_id(session, actor_user_id),
                action="LOCK_FEE_STRUCTURE",
                target_type="FEE_STRUCTURE",
                target_id=struct.id,
                details=json.dumps({"name": struct.name, "is_locked": True}),
            )
        )

        return await FeeStructureService.get_structure_by_id(session, tenant_id, structure_id)

    @staticmethod
    async def unlock_structure(
        session: AsyncSession,
        tenant_id: str,
        structure_id: str,
        actor_user_id: Optional[str] = None,
    ) -> FeeStructureResponse:
        stmt = select(FeeStructure).where(
            FeeStructure.id == structure_id,
            FeeStructure.tenant_id == tenant_id,
        )
        struct = (await session.execute(stmt)).scalars().first()
        if not struct:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Fee structure not found",
            )

        struct.is_locked = False
        struct.updated_at = datetime.now(timezone.utc)
        await session.flush()

        session.add(
            AuditLog(
                actor_user_id=await _resolve_actor_id(session, actor_user_id),
                action="UNLOCK_FEE_STRUCTURE",
                target_type="FEE_STRUCTURE",
                target_id=struct.id,
                details=json.dumps({"name": struct.name, "is_locked": False}),
            )
        )

        return await FeeStructureService.get_structure_by_id(session, tenant_id, structure_id)

    @staticmethod
    async def delete_structure(
        session: AsyncSession,
        tenant_id: str,
        structure_id: str,
        actor_user_id: Optional[str] = None,
    ) -> bool:
        stmt = select(FeeStructure).where(
            FeeStructure.id == structure_id,
            FeeStructure.tenant_id == tenant_id,
        )
        struct = (await session.execute(stmt)).scalars().first()
        if not struct:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Fee structure not found",
            )

        if struct.is_locked:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot delete a locked fee structure",
            )

        # Check assigned students
        assigned_cnt = (
            await session.scalar(
                select(func.count(StudentFeeAssignment.id)).where(
                    StudentFeeAssignment.fee_structure_id == structure_id
                )
            )
        ) or 0
        if assigned_cnt > 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot delete fee structure with {assigned_cnt} assigned student(s)",
            )

        name = struct.name
        code = struct.code
        await session.delete(struct)
        await session.flush()

        session.add(
            AuditLog(
                actor_user_id=await _resolve_actor_id(session, actor_user_id),
                action="DELETE_FEE_STRUCTURE",
                target_type="FEE_STRUCTURE",
                target_id=structure_id,
                details=json.dumps({"name": name, "code": code}),
            )
        )
        return True

    @staticmethod
    async def bulk_assign_to_students(
        session: AsyncSession,
        tenant_id: str,
        structure_id: str,
        data: BulkAssignRequest,
        actor_user_id: Optional[str] = None,
    ) -> BulkAssignResponse:
        # 1. Fetch structure
        struct = (
            await session.execute(
                select(FeeStructure).where(
                    FeeStructure.id == structure_id,
                    FeeStructure.tenant_id == tenant_id,
                )
            )
        ).scalars().first()
        if not struct:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Fee structure not found",
            )

        # 2. Query target enrolled students
        enr_stmt = select(StudentEnrollment).where(
            StudentEnrollment.school_id == tenant_id,
            StudentEnrollment.academic_year_id == struct.academic_year_id,
            StudentEnrollment.class_id == struct.class_id,
            StudentEnrollment.enrollment_status == "ACTIVE",
        )
        if data.section_ids:
            enr_stmt = enr_stmt.where(StudentEnrollment.section_id.in_(data.section_ids))
        if struct.stream_id:
            enr_stmt = enr_stmt.where(StudentEnrollment.stream_id == struct.stream_id)

        enrollments = (await session.execute(enr_stmt)).scalars().all()
        total_targeted = len(enrollments)

        if total_targeted == 0:
            return BulkAssignResponse(
                success=True,
                assigned_count=0,
                skipped_count=0,
                total_targeted=0,
                message="No enrolled students found matching target class and cohort filters",
            )

        # 3. Query existing assignments
        student_ids = [e.student_id for e in enrollments]
        existing_stmt = select(StudentFeeAssignment).where(
            StudentFeeAssignment.tenant_id == tenant_id,
            StudentFeeAssignment.academic_year_id == struct.academic_year_id,
            StudentFeeAssignment.student_id.in_(student_ids),
        )
        existing_map = {
            a.student_id: a for a in (await session.execute(existing_stmt)).scalars().all()
        }

        assigned_count = 0
        skipped_count = 0

        for enr in enrollments:
            curr_assign = existing_map.get(enr.student_id)
            if curr_assign:
                if data.overwrite_existing:
                    curr_assign.fee_structure_id = structure_id
                    curr_assign.is_active = True
                    curr_assign.assigned_at = datetime.now(timezone.utc)
                    assigned_count += 1
                else:
                    skipped_count += 1
            else:
                new_assign = StudentFeeAssignment(
                    tenant_id=tenant_id,
                    student_id=enr.student_id,
                    academic_year_id=struct.academic_year_id,
                    fee_structure_id=structure_id,
                    custom_adjustment_amount=Decimal("0.00"),
                    is_active=True,
                )
                session.add(new_assign)
                assigned_count += 1

        await session.flush()

        session.add(
            AuditLog(
                actor_user_id=await _resolve_actor_id(session, actor_user_id),
                action="BULK_ASSIGN_FEE_STRUCTURE",
                target_type="FEE_STRUCTURE",
                target_id=structure_id,
                details=json.dumps({
                    "structure_name": struct.name,
                    "assigned_count": assigned_count,
                    "skipped_count": skipped_count,
                    "total_targeted": total_targeted,
                }),
            )
        )

        return BulkAssignResponse(
            success=True,
            assigned_count=assigned_count,
            skipped_count=skipped_count,
            total_targeted=total_targeted,
            message=f"Successfully assigned to {assigned_count} student(s) ({skipped_count} skipped)",
        )
