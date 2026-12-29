from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
import json
import uuid
from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException, status
from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.tenant_context import (
    current_tenant_ctx,
    current_tenant_school_id_ctx,
    register_tenant_mapping,
)
from app.db.session import apply_pg_tenant_gucs
from app.models.academic import AcademicYear, Class
from app.models.audit import AuditLog
from app.models.tenant import Tenant
from app.models.user import User
from app.models.fee_ledger import FeePayment, FeeReminderLog, StudentFeeLedger
from app.models.fee_structure import FeeStructure, FeeStructureItem
from app.models.student_lifecycle import (
    GuardianProfile,
    GuardianRelationship,
    StudentEnrollment,
    StudentProfile,
)
from app.schemas.fee_ledger import (
    CronRunResponse,
    FeeDueDateConfirm,
    FeeLedgerCreate,
    FeeLedgerResponse,
    FeePaymentCreate,
    FeePaymentResponse,
    FeeReminderLogResponse,
)
from app.services.audit import record_audit_log
from app.services.notification_service import FeeReminderWindow, NotificationService, fee_reminder_window
from app.services.fee_payment_posting import post_locked_payment
from app.services.fee_payment_reversal import reversals_for


async def _resolve_actor_id(session: AsyncSession, actor_user_id: Optional[str]) -> Optional[str]:
    if not actor_user_id:
        return None
    exists = await session.scalar(select(User.id).where(User.id == actor_user_id))
    return actor_user_id if exists else None


@dataclass
class FeeReminderPage:
    evaluated: int
    reminders: list[FeeReminderLogResponse]
    skipped: dict[str, int]
    next_ledger_id: str | None


class FeeLedgerService:

    @staticmethod
    async def create_or_update_ledger(
        session: AsyncSession,
        tenant_id: str,
        data: FeeLedgerCreate,
        actor_user_id: Optional[str] = None,
    ) -> StudentFeeLedger:
        # Check if ledger already exists for student and academic year
        stmt = select(StudentFeeLedger).where(
            StudentFeeLedger.tenant_id == tenant_id,
            StudentFeeLedger.student_id == data.student_id,
            StudentFeeLedger.academic_year_id == data.academic_year_id,
        )
        ledger = (await session.execute(stmt)).scalars().first()

        if ledger:
            if data.total_amount < ledger.paid_amount:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Total amount ({data.total_amount}) cannot be less than already paid amount ({ledger.paid_amount}).",
                )
            ledger.total_amount = data.total_amount
            ledger.due_date = data.due_date
            ledger.due_date_confirmed = True
            if data.fee_structure_id:
                ledger.fee_structure_id = data.fee_structure_id
            # Recalculate status
            bal = ledger.total_amount - ledger.paid_amount
            if bal <= Decimal("0.00"):
                ledger.status = "PAID"
            elif ledger.paid_amount > Decimal("0.00"):
                ledger.status = "PARTIALLY_PAID"
            else:
                ledger.status = "UNPAID"
            ledger.updated_at = datetime.now(timezone.utc)
        else:
            ledger = StudentFeeLedger(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                student_id=data.student_id,
                academic_year_id=data.academic_year_id,
                fee_structure_id=data.fee_structure_id,
                total_amount=data.total_amount,
                paid_amount=Decimal("0.00"),
                status="UNPAID",
                due_date=data.due_date,
                due_date_confirmed=True,
            )
            session.add(ledger)

        await session.flush()

        valid_actor = await _resolve_actor_id(session, actor_user_id)
        session.add(
            AuditLog(
                actor_user_id=valid_actor,
                action="INITIALIZE_STUDENT_FEE_LEDGER",
                target_type="STUDENT_FEE_LEDGER",
                target_id=ledger.id,
                details=json.dumps({
                    "student_id": ledger.student_id,
                    "total_amount": str(ledger.total_amount),
                    "due_date": str(ledger.due_date),
                }),
            )
        )
        await session.flush()
        return ledger

    @staticmethod
    async def confirm_due_date(
        session: AsyncSession, tenant_id: str, data: FeeDueDateConfirm, actor_user_id: Optional[str] = None,
    ) -> Dict[str, int]:
        """Set the real due date for one class or the whole year, which lets fee reminders use it.

        Generated ledgers can hold a placeholder amount. Those are skipped until someone sets the
        amount, so a parent is never asked for a fee the school did not decide.
        """
        ledger = StudentFeeLedger
        real_total = (
            select(func.sum(FeeStructureItem.amount))
            .where(FeeStructureItem.fee_structure_id == ledger.fee_structure_id)
            .scalar_subquery()
        )
        scope = [
            ledger.tenant_id == tenant_id,
            ledger.academic_year_id == data.academic_year_id,
            ledger.total_amount > ledger.paid_amount,
        ]
        if data.class_id:
            scope.append(ledger.student_id.in_(select(StudentEnrollment.student_id).where(
                StudentEnrollment.school_id == tenant_id,
                StudentEnrollment.academic_year_id == data.academic_year_id,
                StudentEnrollment.class_id == data.class_id,
            )))
        unpaid = await session.scalar(select(func.count(ledger.id)).where(*scope)) or 0
        ready = (await session.scalars(
            select(ledger)
            .where(*scope, or_(ledger.due_date_confirmed.is_(True), ledger.total_amount == real_total))
            .order_by(ledger.id).with_for_update()
        )).all()
        for row in ready:
            row.due_date = data.due_date
            row.due_date_confirmed = True
        await session.flush()
        await record_audit_log(
            session, actor_user_id, "CONFIRM_FEE_DUE_DATE", "ACADEMIC_YEAR", data.academic_year_id,
            school_id=tenant_id, details={
                "class_id": data.class_id, "due_date": data.due_date.isoformat(),
                "updated": len(ready), "needs_amount": unpaid - len(ready),
            },
        )
        return {"updated": len(ready), "needs_amount": unpaid - len(ready)}

    @staticmethod
    async def auto_sync_enrollments_to_ledgers(
        session: AsyncSession,
        tenant_id: str,
        academic_year_id: Optional[str] = None,
        class_id: Optional[str] = None,
    ) -> int:
        """
        Auto-generates student fee ledgers for all students enrolled in a class who don't have a ledger yet,
        tying them to that class's specific fee structure.
        Admin users never need to manually create fee ledgers.
        """
        # Resolve academic year if not provided
        if not academic_year_id:
            ay = await session.scalar(
                select(AcademicYear.id).where(
                    AcademicYear.school_id == tenant_id,
                ).limit(1)
            )
            if not ay:
                return 0
            academic_year_id = ay

        # 1. Fetch active fee structures for this academic year
        fs_stmt = select(FeeStructure).where(
            FeeStructure.tenant_id == tenant_id,
            FeeStructure.academic_year_id == academic_year_id,
            FeeStructure.is_active == True,
        )
        if class_id:
            fs_stmt = fs_stmt.where(FeeStructure.class_id == class_id)
        structures = (await session.execute(fs_stmt)).scalars().all()
        struct_by_class = {s.class_id: s for s in structures}

        # Pre-compute structure totals from items
        struct_totals = {}
        for s in structures:
            items_sum = await session.scalar(
                select(func.coalesce(func.sum(FeeStructureItem.amount), Decimal("0.00")))
                .where(FeeStructureItem.fee_structure_id == s.id)
            ) or Decimal("0.00")
            struct_totals[s.id] = items_sum if items_sum > Decimal("0.00") else Decimal("50000.00")

        # 2. Fetch student enrollments
        enr_stmt = select(StudentEnrollment).where(
            StudentEnrollment.school_id == tenant_id,
            StudentEnrollment.academic_year_id == academic_year_id,
        )
        if class_id:
            enr_stmt = enr_stmt.where(StudentEnrollment.class_id == class_id)
        enrollments = (await session.execute(enr_stmt)).scalars().all()

        # 3. Existing ledgers
        ex_stmt = select(StudentFeeLedger.student_id).where(
            StudentFeeLedger.tenant_id == tenant_id,
            StudentFeeLedger.academic_year_id == academic_year_id,
        )
        existing_student_ids = set((await session.execute(ex_stmt)).scalars().all())

        created = 0
        for enr in enrollments:
            if enr.student_id not in existing_student_ids:
                fs = struct_by_class.get(enr.class_id)
                total_amt = struct_totals.get(fs.id, Decimal("50000.00")) if fs else Decimal("50000.00")
                ledger = StudentFeeLedger(
                    id=str(uuid.uuid4()),
                    tenant_id=tenant_id,
                    student_id=enr.student_id,
                    academic_year_id=academic_year_id,
                    fee_structure_id=fs.id if fs else None,
                    total_amount=total_amt,
                    paid_amount=Decimal("0.00"),
                    status="UNPAID",
                    due_date=date(2026, 12, 31),
                )
                session.add(ledger)
                existing_student_ids.add(enr.student_id)
                created += 1

        if created > 0:
            await session.flush()
        return created

    @staticmethod
    async def get_ledger_by_id(
        session: AsyncSession,
        tenant_id: str,
        ledger_id: str,
    ) -> Optional[FeeLedgerResponse]:
        stmt = (
            select(
                StudentFeeLedger,
                StudentProfile.full_name.label("student_name"),
                StudentProfile.admission_number,
                StudentProfile.student_mobile,
                StudentProfile.primary_contact_number,
                Class.name.label("class_name"),
                AcademicYear.name.label("ay_name"),
                FeeStructure.name.label("fs_name"),
                GuardianProfile.display_name.label("parent_name"),
                GuardianProfile.relationship_contact_phone.label("parent_phone"),
            )
            .join(StudentProfile, StudentFeeLedger.student_id == StudentProfile.id)
            .join(AcademicYear, StudentFeeLedger.academic_year_id == AcademicYear.id)
            .outerjoin(FeeStructure, StudentFeeLedger.fee_structure_id == FeeStructure.id)
            .outerjoin(
                StudentEnrollment,
                (StudentEnrollment.student_id == StudentProfile.id)
                & (StudentEnrollment.academic_year_id == StudentFeeLedger.academic_year_id),
            )
            .outerjoin(Class, StudentEnrollment.class_id == Class.id)
            .outerjoin(
                GuardianRelationship,
                (GuardianRelationship.student_id == StudentProfile.id)
                & (GuardianRelationship.is_primary_contact == True),
            )
            .outerjoin(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
            .where(
                StudentFeeLedger.id == ledger_id,
                StudentFeeLedger.tenant_id == tenant_id,
            )
            .options(selectinload(StudentFeeLedger.payments))
            .limit(1)
        )
        row = (await session.execute(stmt)).first()
        if not row:
            return None

        ledger, s_name, adm_no, s_mobile, s_primary, c_name, ay_name, fs_name, g_name, g_phone = row
        phone = s_primary or g_phone or s_mobile or "N/A"
        parent = g_name or "Parent / Guardian"
        reversed_ = await reversals_for(session, tenant_id, [p.id for p in ledger.payments])
        payment_items = [
            FeePaymentResponse(
                id=p.id,
                ledger_id=p.ledger_id,
                student_id=p.student_id,
                receipt_number=p.receipt_number,
                amount=p.amount,
                payment_mode=p.payment_mode,
                transaction_ref=p.transaction_ref,
                paid_at=p.paid_at,
                notes=p.notes,
                reversal_kind=reversed_[p.id].kind if p.id in reversed_ else None,
                reversed_at=reversed_[p.id].reversed_at if p.id in reversed_ else None,
            )
            for p in ledger.payments
        ]
        return FeeLedgerResponse(
            id=ledger.id,
            tenant_id=ledger.tenant_id,
            student_id=ledger.student_id,
            student_name=s_name or "Unknown Student",
            admission_number=adm_no or "N/A",
            class_name=c_name or "General",
            parent_name=parent,
            parent_phone=phone,
            academic_year_id=ledger.academic_year_id,
            academic_year_name=ay_name,
            fee_structure_id=ledger.fee_structure_id,
            fee_structure_name=fs_name,
            total_amount=ledger.total_amount,
            paid_amount=ledger.paid_amount,
            balance_amount=ledger.total_amount - ledger.paid_amount,
            status=ledger.status,
            due_date=ledger.due_date,
            due_date_confirmed=ledger.due_date_confirmed,
            last_payment_date=ledger.last_payment_date,
            created_at=ledger.created_at,
            updated_at=ledger.updated_at,
            payments=payment_items,
        )

    @staticmethod
    async def list_ledgers(
        session: AsyncSession,
        tenant_id: str,
        academic_year_id: Optional[str] = None,
        class_id: Optional[str] = None,
        status_filter: Optional[str] = None,
        only_defaulters: bool = False,
        search: Optional[str] = None,
        auto_sync: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> List[FeeLedgerResponse]:
        # Decouple auto-sync from hot path; only sync when explicitly requested
        if auto_sync:
            await FeeLedgerService.auto_sync_enrollments_to_ledgers(
                session=session,
                tenant_id=tenant_id,
                academic_year_id=academic_year_id,
                class_id=class_id,
            )

        stmt = (
            select(
                StudentFeeLedger,
                StudentProfile.full_name.label("student_name"),
                StudentProfile.admission_number,
                StudentProfile.student_mobile,
                StudentProfile.primary_contact_number,
                Class.name.label("class_name"),
                AcademicYear.name.label("ay_name"),
                FeeStructure.name.label("fs_name"),
                GuardianProfile.display_name.label("parent_name"),
                GuardianProfile.relationship_contact_phone.label("parent_phone"),
            )
            .join(StudentProfile, StudentFeeLedger.student_id == StudentProfile.id)
            .join(AcademicYear, StudentFeeLedger.academic_year_id == AcademicYear.id)
            .outerjoin(FeeStructure, StudentFeeLedger.fee_structure_id == FeeStructure.id)
            .outerjoin(
                StudentEnrollment,
                (StudentEnrollment.student_id == StudentProfile.id)
                & (StudentEnrollment.academic_year_id == StudentFeeLedger.academic_year_id),
            )
            .outerjoin(Class, StudentEnrollment.class_id == Class.id)
            .outerjoin(
                GuardianRelationship,
                (GuardianRelationship.student_id == StudentProfile.id)
                & (GuardianRelationship.is_primary_contact == True),
            )
            .outerjoin(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
            .where(StudentFeeLedger.tenant_id == tenant_id)
            .options(selectinload(StudentFeeLedger.payments))
        )

        if academic_year_id:
            stmt = stmt.where(StudentFeeLedger.academic_year_id == academic_year_id)
        if class_id:
            stmt = stmt.where(StudentEnrollment.class_id == class_id)
        if status_filter and status_filter.upper() != "ALL":
            stmt = stmt.where(StudentFeeLedger.status == status_filter.upper())
        if only_defaulters:
            stmt = stmt.where((StudentFeeLedger.total_amount - StudentFeeLedger.paid_amount) > Decimal("0.00"))
        if search:
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    StudentProfile.full_name.ilike(term),
                    StudentProfile.admission_number.ilike(term),
                    Class.name.ilike(term),
                )
            )

        stmt = stmt.order_by(StudentFeeLedger.created_at.desc()).limit(min(max(1, limit), 1000)).offset(max(0, offset))
        rows = (await session.execute(stmt)).all()
        reversed_ = await reversals_for(session, tenant_id, [p.id for row in rows for p in row[0].payments])

        results: List[FeeLedgerResponse] = []
        for ledger, s_name, adm_no, s_mobile, s_primary, c_name, ay_name, fs_name, g_name, g_phone in rows:
            # Authoritative single source of truth: strictly prioritize primary_contact_number
            phone = s_primary or g_phone or s_mobile or "N/A"
            parent = g_name or "Parent / Guardian"
            payment_items = [
                FeePaymentResponse(
                    id=p.id,
                    ledger_id=p.ledger_id,
                    student_id=p.student_id,
                    receipt_number=p.receipt_number,
                    amount=p.amount,
                    payment_mode=p.payment_mode,
                    transaction_ref=p.transaction_ref,
                    paid_at=p.paid_at,
                    notes=p.notes,
                    reversal_kind=reversed_[p.id].kind if p.id in reversed_ else None,
                    reversed_at=reversed_[p.id].reversed_at if p.id in reversed_ else None,
                )
                for p in ledger.payments
            ]

            results.append(
                FeeLedgerResponse(
                    id=ledger.id,
                    tenant_id=ledger.tenant_id,
                    student_id=ledger.student_id,
                    student_name=s_name or "Unknown Student",
                    admission_number=adm_no or "N/A",
                    class_name=c_name or "General",
                    parent_name=parent,
                    parent_phone=phone,
                    academic_year_id=ledger.academic_year_id,
                    academic_year_name=ay_name,
                    fee_structure_id=ledger.fee_structure_id,
                    fee_structure_name=fs_name,
                    total_amount=ledger.total_amount,
                    paid_amount=ledger.paid_amount,
                    balance_amount=ledger.total_amount - ledger.paid_amount,
                    status=ledger.status,
                    due_date=ledger.due_date,
                    due_date_confirmed=ledger.due_date_confirmed,
                    last_payment_date=ledger.last_payment_date,
                    created_at=ledger.created_at,
                    updated_at=ledger.updated_at,
                    payments=payment_items,
                )
            )

        return results

    @staticmethod
    async def record_payment(
        session: AsyncSession,
        tenant_id: str,
        ledger_id: str,
        data: FeePaymentCreate,
        actor_user_id: Optional[str] = None,
    ) -> Tuple[FeePaymentResponse, FeeLedgerResponse]:
        # 1. ACID Row Lock on Ledger
        stmt = (
            select(StudentFeeLedger)
            .where(
                StudentFeeLedger.id == ledger_id,
                StudentFeeLedger.tenant_id == tenant_id,
            )
            .with_for_update()
        )
        ledger = (await session.execute(stmt)).scalars().first()
        if not ledger:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Student fee ledger not found",
            )

        # The ledger is locked, so a repeated submit of the same bank or UPI reference is caught here.
        # Counter cash shares one drawer reference across many payments.
        reference = (data.transaction_ref or "").strip()
        if reference and not reference.startswith("POS-DRAWER:"):
            same = (await session.scalars(select(FeePayment.id).where(
                FeePayment.tenant_id == tenant_id, FeePayment.ledger_id == ledger.id,
                FeePayment.transaction_ref == reference,
            ))).all()
            if len(same) > len(await reversals_for(session, tenant_id, same)):
                raise HTTPException(
                    status.HTTP_409_CONFLICT, "A payment with this transaction reference is already recorded.",
                )

        valid_actor = await session.scalar(
            select(User.id).where(User.id == actor_user_id, User.school_id == tenant_id)
        ) if actor_user_id else None
        payment = await post_locked_payment(
            session, ledger, amount=data.amount, payment_mode=data.payment_mode,
            transaction_ref=reference or None, actor_user_id=valid_actor, notes=data.notes,
        )
        receipt_num = payment.receipt_number
        remaining = ledger.total_amount - ledger.paid_amount

        # 5. Audit Log
        session.add(
            AuditLog(
                school_id=tenant_id,
                actor_user_id=valid_actor,
                action="RECORD_PARTIAL_FEE_PAYMENT",
                target_type="FEE_PAYMENT",
                target_id=payment.id,
                details=json.dumps({
                    "receipt_number": receipt_num,
                    "amount": str(payment.amount),
                    "new_paid_total": str(ledger.paid_amount),
                    "remaining_balance": str(remaining),
                    "payment_mode": payment.payment_mode,
                }),
            )
        )

        await session.flush()

        # Fetch enriched single ledger response directly without full scan or auto-sync
        updated_ledger_res = await FeeLedgerService.get_ledger_by_id(
            session=session,
            tenant_id=tenant_id,
            ledger_id=ledger.id,
        )
        if not updated_ledger_res:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to reload ledger")

        payment_res = FeePaymentResponse.model_validate(payment)
        return payment_res, updated_ledger_res

    @staticmethod
    async def run_reminder_cron(
        session: AsyncSession,
        tenant_id: str,
        academic_year_id: Optional[str] = None,
        actor_user_id: Optional[str] = None,
        tenant_name: Optional[str] = None,
    ) -> CronRunResponse:
        """Run the manual overdue scan in stable ledger-ID pages."""
        window = await fee_reminder_window(session, tenant_id)
        school_label = tenant_name or await session.scalar(
            select(Tenant.name).where(Tenant.school_id == tenant_id)
        ) or "WebKoder School ERP Software"

        dispatched: list[FeeReminderLogResponse] = []
        skipped: dict[str, int] = {}
        cursor = None
        total = 0
        while True:
            page = await FeeLedgerService.scan_overdue_reminder_page(
                session, tenant_id, window, due_before=window.local_date, limit=100,
                after_ledger_id=cursor, academic_year_id=academic_year_id,
                actor_user_id=actor_user_id, school_name=school_label,
            )
            total += page.evaluated
            dispatched.extend(page.reminders)
            for reason, count in page.skipped.items():
                skipped[reason] = skipped.get(reason, 0) + count
            cursor = page.next_ledger_id
            if cursor is None:
                break

        valid_actor = await session.scalar(
            select(User.id).where(User.id == actor_user_id, User.school_id == tenant_id)
        ) if actor_user_id else None
        session.add(AuditLog(
            school_id=tenant_id,
            actor_user_id=valid_actor,
            action="TRIGGER_MONTHLY_FEE_REMINDER_CRON",
            target_type="CRON_JOB",
            target_id="FEE_SMS_CRON",
            details=json.dumps({
                "defaulters_count": total,
                "simulated_count": len(dispatched),
                "skipped": skipped,
            }),
        ))
        await session.flush()
        return CronRunResponse(
            success=True,
            total_defaulters_found=total,
            messages_dispatched=len(dispatched),
            reminders=dispatched,
            skipped=skipped,
        )

    @staticmethod
    async def scan_overdue_reminder_page(
        session: AsyncSession,
        school_id: str,
        window: FeeReminderWindow,
        *,
        due_before: date,
        limit: int,
        after_ledger_id: str | None = None,
        academic_year_id: str | None = None,
        actor_user_id: str | None = None,
        school_name: str | None = None,
    ) -> FeeReminderPage:
        if not 1 <= limit <= 100:
            raise ValueError("Fee reminder page size must be between 1 and 100")
        label = school_name or await session.scalar(
            select(Tenant.name).where(Tenant.school_id == school_id)
        ) or "WebKoder School ERP Software"
        ledger = StudentFeeLedger
        candidates = (
            select(ledger.id, StudentProfile.full_name)
            .join(StudentProfile, (StudentProfile.id == ledger.student_id) & (StudentProfile.school_id == school_id))
            .where(
                ledger.tenant_id == school_id,
                ledger.total_amount > ledger.paid_amount,
                ledger.due_date < due_before,
            )
            .order_by(ledger.id)
            .limit(limit + 1)
        )
        if academic_year_id is not None:
            candidates = candidates.where(ledger.academic_year_id == academic_year_id)
        if after_ledger_id is not None:
            candidates = candidates.where(ledger.id > after_ledger_id)

        rows = (await session.execute(candidates)).all()
        dispatched: list[FeeReminderLogResponse] = []
        skipped = dict.fromkeys(("already_reminded", "missing_contact", "missing_record", "no_longer_due"), 0)
        business_rejections = {400: "missing_contact", 404: "missing_record", 409: "no_longer_due"}
        for ledger_id, student_name in rows[:limit]:
            try:
                reminder, created = await NotificationService.dispatch_fee_payment_reminder(
                    session, school_id, ledger_id, actor_user_id, label,
                    window=window, due_before=due_before,
                )
            except HTTPException as exc:
                reason = business_rejections.get(exc.status_code)
                if reason is None:
                    raise
                skipped[reason] += 1
                continue
            if created:
                dispatched.append(FeeReminderLogResponse.model_validate(reminder).model_copy(
                    update={"student_name": student_name},
                ))
            else:
                skipped["already_reminded"] += 1
        next_id = rows[limit - 1][0] if len(rows) > limit else None
        return FeeReminderPage(min(len(rows), limit), dispatched, skipped, next_id)

    @staticmethod
    async def send_single_reminder(
        session: AsyncSession,
        tenant_id: str,
        ledger_id: str,
        actor_user_id: Optional[str] = None,
    ) -> FeeReminderLogResponse:
        """
        One-click SMS reminder endpoint for an individual student's fee ledger row.
        Dynamically fetches primary_contact_number via centralized NotificationService.
        """
        reminder, created = await NotificationService.dispatch_fee_payment_reminder(
            session=session,
            tenant_id=tenant_id,
            ledger_id=ledger_id,
            actor_user_id=actor_user_id,
        )

        prof = await session.get(StudentProfile, reminder.student_id)
        student_name = prof.full_name if prof else "Student"

        return FeeReminderLogResponse.model_validate(reminder).model_copy(
            update={"student_name": student_name, "already_reminded": not created},
        )

    @staticmethod
    async def list_reminder_logs(
        session: AsyncSession,
        tenant_id: str,
        limit: int = 50,
    ) -> List[FeeReminderLogResponse]:
        stmt = (
            select(
                FeeReminderLog,
                StudentProfile.full_name.label("student_name"),
            )
            .join(StudentProfile, FeeReminderLog.student_id == StudentProfile.id)
            .where(FeeReminderLog.tenant_id == tenant_id)
            .order_by(FeeReminderLog.sent_at.desc())
            .limit(limit)
        )
        rows = (await session.execute(stmt)).all()
        return [
            FeeReminderLogResponse(
                id=log.id,
                ledger_id=log.ledger_id,
                student_id=log.student_id,
                student_name=s_name,
                recipient_phone=log.recipient_phone,
                recipient_name=log.recipient_name,
                notified_balance=log.notified_balance,
                channel=log.channel,
                message_body=log.message_body,
                delivery_status=log.delivery_status,
                sent_at=log.sent_at,
            )
            for log, s_name in rows
        ]

    @staticmethod
    async def run_active_tenants_reminder_cron(
        session: AsyncSession,
        *,
        academic_year_id: Optional[str] = None,
        actor_user_id: Optional[str] = None,
        target_tenant_ids: Optional[List[uuid.UUID]] = None,
    ) -> Dict[str, Any]:
        """
        Multi-tenant background cron runner (Gate MT-9).

        Queries all `ACTIVE` tenants (automatically skipping `SUSPENDED` / `ARCHIVED` schools),
        binds `current_tenant_ctx` per school inside `try...finally`, dispatches isolated overdue
        reminders branded with `tenant.name`, and resets context tokens between iterations.
        """
        stmt = (
            select(Tenant)
            .where(Tenant.status == "ACTIVE")
            .execution_options(ignore_tenant=True)
            .order_by(Tenant.created_at.asc())
        )
        if target_tenant_ids is not None:
            stmt = stmt.where(Tenant.id.in_(target_tenant_ids))

        active_tenants = (await session.execute(stmt)).scalars().all()

        per_tenant: List[Dict[str, Any]] = []
        all_reminders: List[FeeReminderLogResponse] = []
        total_defaulters = 0
        total_dispatched = 0

        for tenant in active_tenants:
            school_id = tenant.school_id or str(tenant.id)
            register_tenant_mapping(tenant.id, school_id)
            tenant_token = current_tenant_ctx.set(tenant.id)
            school_token = current_tenant_school_id_ctx.set(school_id)
            await apply_pg_tenant_gucs(session, tenant.id, school_id, bypass_rls=False)
            try:
                cron_res = await FeeLedgerService.run_reminder_cron(
                    session=session,
                    tenant_id=school_id,
                    academic_year_id=academic_year_id,
                    actor_user_id=actor_user_id,
                    tenant_name=tenant.name,
                )
                total_defaulters += cron_res.total_defaulters_found
                total_dispatched += cron_res.messages_dispatched
                all_reminders.extend(cron_res.reminders)
                per_tenant.append(
                    {
                        "tenant_id": str(tenant.id),
                        "school_id": school_id,
                        "tenant_name": tenant.name,
                        "defaulters_found": cron_res.total_defaulters_found,
                        "messages_dispatched": cron_res.messages_dispatched,
                    }
                )
            finally:
                current_tenant_school_id_ctx.reset(school_token)
                current_tenant_ctx.reset(tenant_token)

        return {
            "success": True,
            "tenants_processed": len(active_tenants),
            "total_defaulters_found": total_defaulters,
            "messages_dispatched": total_dispatched,
            "per_tenant": per_tenant,
            "reminders": all_reminders,
        }
