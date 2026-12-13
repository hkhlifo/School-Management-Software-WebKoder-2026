from datetime import datetime, timezone
import json
from typing import List, Optional, Tuple
from fastapi import HTTPException, status
from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fee_head import FeeCategory, FeeHead, FeeFrequencyType
from app.models.fee_structure import FeeStructure, FeeStructureItem, StudentFeeAssignment
from app.models.audit import AuditLog
from app.schemas.fee_head import (
    FeeCategoryCreate,
    FeeCategoryResponse,
    FeeCategoryUpdate,
    FeeHeadCreate,
    FeeHeadResponse,
    FeeHeadUpdate,
)


class FeeHeadService:
    @staticmethod
    async def create_category(
        session: AsyncSession,
        tenant_id: str,
        data: FeeCategoryCreate,
        actor_user_id: Optional[str] = None,
    ) -> FeeCategoryResponse:
        # Check unique code per tenant
        stmt = select(FeeCategory).where(
            FeeCategory.tenant_id == tenant_id,
            FeeCategory.code == data.code,
        )
        existing = (await session.execute(stmt)).scalars().first()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Fee category code '{data.code}' already exists for this tenant",
            )

        category = FeeCategory(
            tenant_id=tenant_id,
            name=data.name.strip(),
            code=data.code.strip().upper(),
            description=data.description.strip() if data.description else None,
            is_active=data.is_active,
        )
        session.add(category)
        await session.flush()

        # Audit
        session.add(
            AuditLog(
                actor_user_id=actor_user_id,
                action="CREATE_FEE_CATEGORY",
                target_type="FEE_CATEGORY",
                target_id=category.id,
                details=json.dumps({"name": category.name, "code": category.code}),
            )
        )

        return FeeCategoryResponse(
            id=category.id,
            tenant_id=category.tenant_id,
            name=category.name,
            code=category.code,
            description=category.description,
            is_active=category.is_active,
            created_at=category.created_at,
            updated_at=category.updated_at,
            heads_count=0,
        )

    @staticmethod
    async def list_categories(
        session: AsyncSession,
        tenant_id: str,
        is_active: Optional[bool] = None,
    ) -> List[FeeCategoryResponse]:
        # Count fee_heads per category
        count_subquery = (
            select(
                FeeHead.category_id,
                func.count(FeeHead.id).label("cnt"),
            )
            .where(FeeHead.tenant_id == tenant_id)
            .group_by(FeeHead.category_id)
            .subquery()
        )

        stmt = (
            select(
                FeeCategory,
                func.coalesce(count_subquery.c.cnt, 0).label("heads_count"),
            )
            .outerjoin(count_subquery, FeeCategory.id == count_subquery.c.category_id)
            .where(FeeCategory.tenant_id == tenant_id)
        )

        if is_active is not None:
            stmt = stmt.where(FeeCategory.is_active == is_active)

        stmt = stmt.order_by(FeeCategory.name)
        rows = (await session.execute(stmt)).all()

        return [
            FeeCategoryResponse(
                id=cat.id,
                tenant_id=cat.tenant_id,
                name=cat.name,
                code=cat.code,
                description=cat.description,
                is_active=cat.is_active,
                created_at=cat.created_at,
                updated_at=cat.updated_at,
                heads_count=heads_cnt,
            )
            for cat, heads_cnt in rows
        ]

    @staticmethod
    async def create_fee_head(
        session: AsyncSession,
        tenant_id: str,
        data: FeeHeadCreate,
        actor_user_id: Optional[str] = None,
    ) -> FeeHeadResponse:
        # Validate category exists and belongs to tenant
        cat_stmt = select(FeeCategory).where(
            FeeCategory.id == data.category_id,
            FeeCategory.tenant_id == tenant_id,
        )
        category = (await session.execute(cat_stmt)).scalars().first()
        if not category:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Referenced fee category does not exist for this tenant",
            )

        # Validate unique code per tenant
        head_stmt = select(FeeHead).where(
            FeeHead.tenant_id == tenant_id,
            FeeHead.code == data.code,
        )
        existing = (await session.execute(head_stmt)).scalars().first()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Fee head code '{data.code}' already exists for this tenant",
            )

        fee_head = FeeHead(
            tenant_id=tenant_id,
            category_id=category.id,
            name=data.name.strip(),
            code=data.code.strip().upper(),
            frequency_type=data.frequency_type,
            is_refundable=data.is_refundable,
            is_taxable=data.is_taxable,
            hsn_sac_code=data.hsn_sac_code.strip() if data.hsn_sac_code else None,
            gst_rate_pct=data.gst_rate_pct,
            ledger_account_code=data.ledger_account_code.strip(),
            is_active=data.is_active,
        )
        session.add(fee_head)
        await session.flush()

        session.add(
            AuditLog(
                actor_user_id=actor_user_id,
                action="CREATE_FEE_HEAD",
                target_type="FEE_HEAD",
                target_id=fee_head.id,
                details=json.dumps({
                    "name": fee_head.name,
                    "code": fee_head.code,
                    "category": category.name,
                    "is_taxable": fee_head.is_taxable,
                }),
            )
        )

        return FeeHeadResponse(
            id=fee_head.id,
            tenant_id=fee_head.tenant_id,
            category_id=fee_head.category_id,
            category_name=category.name,
            category_code=category.code,
            name=fee_head.name,
            code=fee_head.code,
            frequency_type=fee_head.frequency_type,
            is_refundable=fee_head.is_refundable,
            is_taxable=fee_head.is_taxable,
            hsn_sac_code=fee_head.hsn_sac_code,
            gst_rate_pct=fee_head.gst_rate_pct,
            ledger_account_code=fee_head.ledger_account_code,
            is_active=fee_head.is_active,
            created_at=fee_head.created_at,
            updated_at=fee_head.updated_at,
        )

    @staticmethod
    async def list_fee_heads(
        session: AsyncSession,
        tenant_id: str,
        category_id: Optional[str] = None,
        is_active: Optional[bool] = None,
        is_taxable: Optional[bool] = None,
        frequency_type: Optional[FeeFrequencyType] = None,
        search: Optional[str] = None,
    ) -> Tuple[List[FeeHeadResponse], int]:
        stmt = (
            select(FeeHead, FeeCategory.name.label("cat_name"), FeeCategory.code.label("cat_code"))
            .join(FeeCategory, FeeHead.category_id == FeeCategory.id)
            .where(FeeHead.tenant_id == tenant_id)
        )

        if category_id:
            stmt = stmt.where(FeeHead.category_id == category_id)
        if is_active is not None:
            stmt = stmt.where(FeeHead.is_active == is_active)
        if is_taxable is not None:
            stmt = stmt.where(FeeHead.is_taxable == is_taxable)
        if frequency_type:
            stmt = stmt.where(FeeHead.frequency_type == frequency_type)
        if search:
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                (FeeHead.name.ilike(term)) | (FeeHead.code.ilike(term)) | (FeeHead.ledger_account_code.ilike(term))
            )

        stmt = stmt.order_by(FeeCategory.name, FeeHead.name)
        rows = (await session.execute(stmt)).all()

        items = [
            FeeHeadResponse(
                id=head.id,
                tenant_id=head.tenant_id,
                category_id=head.category_id,
                category_name=cat_name,
                category_code=cat_code,
                name=head.name,
                code=head.code,
                frequency_type=head.frequency_type,
                is_refundable=head.is_refundable,
                is_taxable=head.is_taxable,
                hsn_sac_code=head.hsn_sac_code,
                gst_rate_pct=head.gst_rate_pct,
                ledger_account_code=head.ledger_account_code,
                is_active=head.is_active,
                created_at=head.created_at,
                updated_at=head.updated_at,
            )
            for head, cat_name, cat_code in rows
        ]
        return items, len(items)

    @staticmethod
    async def update_fee_head(
        session: AsyncSession,
        tenant_id: str,
        head_id: str,
        data: FeeHeadUpdate,
        actor_user_id: Optional[str] = None,
    ) -> FeeHeadResponse:
        stmt = select(FeeHead).where(FeeHead.id == head_id, FeeHead.tenant_id == tenant_id)
        fee_head = (await session.execute(stmt)).scalars().first()
        if not fee_head:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Fee head not found",
            )

        if data.category_id and data.category_id != fee_head.category_id:
            cat_stmt = select(FeeCategory).where(
                FeeCategory.id == data.category_id,
                FeeCategory.tenant_id == tenant_id,
            )
            cat = (await session.execute(cat_stmt)).scalars().first()
            if not cat:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Referenced category not found",
                )
            fee_head.category_id = data.category_id

        if data.name is not None:
            fee_head.name = data.name.strip()
        if data.frequency_type is not None:
            fee_head.frequency_type = data.frequency_type
        if data.is_refundable is not None:
            fee_head.is_refundable = data.is_refundable
        if data.is_taxable is not None:
            fee_head.is_taxable = data.is_taxable
        if data.hsn_sac_code is not None:
            fee_head.hsn_sac_code = data.hsn_sac_code.strip() if data.hsn_sac_code else None
        if data.gst_rate_pct is not None:
            fee_head.gst_rate_pct = data.gst_rate_pct
        if data.ledger_account_code is not None:
            fee_head.ledger_account_code = data.ledger_account_code.strip()
        if data.is_active is not None:
            fee_head.is_active = data.is_active

        fee_head.updated_at = datetime.now(timezone.utc)
        await session.flush()

        cat = (await session.execute(select(FeeCategory).where(FeeCategory.id == fee_head.category_id))).scalars().first()

        session.add(
            AuditLog(
                actor_user_id=actor_user_id,
                action="UPDATE_FEE_HEAD",
                target_type="FEE_HEAD",
                target_id=fee_head.id,
                details=json.dumps({"name": fee_head.name, "is_active": fee_head.is_active}),
            )
        )

        return FeeHeadResponse(
            id=fee_head.id,
            tenant_id=fee_head.tenant_id,
            category_id=fee_head.category_id,
            category_name=cat.name if cat else None,
            category_code=cat.code if cat else None,
            name=fee_head.name,
            code=fee_head.code,
            frequency_type=fee_head.frequency_type,
            is_refundable=fee_head.is_refundable,
            is_taxable=fee_head.is_taxable,
            hsn_sac_code=fee_head.hsn_sac_code,
            gst_rate_pct=fee_head.gst_rate_pct,
            ledger_account_code=fee_head.ledger_account_code,
            is_active=fee_head.is_active,
            created_at=fee_head.created_at,
            updated_at=fee_head.updated_at,
        )

    @staticmethod
    async def toggle_status(
        session: AsyncSession,
        tenant_id: str,
        head_id: str,
        is_active: bool,
        actor_user_id: Optional[str] = None,
    ) -> FeeHeadResponse:
        return await FeeHeadService.update_fee_head(
            session=session,
            tenant_id=tenant_id,
            head_id=head_id,
            data=FeeHeadUpdate(is_active=is_active),
            actor_user_id=actor_user_id,
        )

    @staticmethod
    async def delete_fee_head(
        session: AsyncSession,
        tenant_id: str,
        head_id: str,
        actor_user_id: Optional[str] = None,
    ) -> bool:
        stmt = select(FeeHead).where(FeeHead.id == head_id, FeeHead.tenant_id == tenant_id)
        fee_head = (await session.execute(stmt)).scalars().first()
        if not fee_head:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Fee head not found",
            )

        # Check if head is part of any locked fee structures
        locked_struct_stmt = (
            select(FeeStructure.name)
            .join(FeeStructureItem, FeeStructureItem.fee_structure_id == FeeStructure.id)
            .where(
                FeeStructureItem.fee_head_id == head_id,
                FeeStructure.tenant_id == tenant_id,
                FeeStructure.is_locked == True,
            )
        )
        locked_struct = (await session.execute(locked_struct_stmt)).scalars().first()
        if locked_struct:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot delete fee head referenced in locked fee structure '{locked_struct}'",
            )

        # Check if head is part of any fee structure assigned to active students
        assigned_cnt = (
            await session.scalar(
                select(func.count(StudentFeeAssignment.id))
                .join(FeeStructureItem, FeeStructureItem.fee_structure_id == StudentFeeAssignment.fee_structure_id)
                .where(
                    FeeStructureItem.fee_head_id == head_id,
                    StudentFeeAssignment.tenant_id == tenant_id,
                )
            )
        ) or 0
        if assigned_cnt > 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot delete fee head assigned to {assigned_cnt} student(s)",
            )

        name = fee_head.name
        code = fee_head.code

        # Cleanly decouple/remove from fee structure items within this tenant
        await session.execute(
            text("DELETE FROM fee_structure_items WHERE fee_head_id = :hid AND tenant_id = :tenant_id"),
            {"hid": head_id, "tenant_id": tenant_id},
        )

        await session.delete(fee_head)
        await session.flush()

        session.add(
            AuditLog(
                school_id=tenant_id,
                actor_user_id=actor_user_id,
                action="DELETE_FEE_HEAD",
                target_type="FEE_HEAD",
                target_id=head_id,
                details=json.dumps({"name": name, "code": code}),
            )
        )
        return True

    @staticmethod
    async def delete_category(
        session: AsyncSession,
        tenant_id: str,
        category_id: str,
        actor_user_id: Optional[str] = None,
    ) -> bool:
        stmt = select(FeeCategory).where(FeeCategory.id == category_id, FeeCategory.tenant_id == tenant_id)
        category = (await session.execute(stmt)).scalars().first()
        if not category:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Fee category not found",
            )

        # Check if category has any fee heads
        heads_cnt = (
            await session.scalar(
                select(func.count(FeeHead.id)).where(
                    FeeHead.tenant_id == tenant_id,
                    FeeHead.category_id == category_id,
                )
            )
        ) or 0

        if heads_cnt > 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot delete category with {heads_cnt} active fee head(s). Please delete or reassign heads first.",
            )

        # Decouple any legacy structures
        await session.execute(
            text("UPDATE fee_structures SET fee_category_id = NULL WHERE fee_category_id = :cat_id"),
            {"cat_id": category_id},
        )

        name = category.name
        code = category.code

        await session.delete(category)
        await session.flush()

        session.add(
            AuditLog(
                actor_user_id=actor_user_id,
                action="DELETE_FEE_CATEGORY",
                target_type="FEE_CATEGORY",
                target_id=category_id,
                details=json.dumps({"name": name, "code": code}),
            )
        )
        return True
