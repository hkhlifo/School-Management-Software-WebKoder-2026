import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional, Tuple
from fastapi import HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cashier_pos import CashierSession, PosCashTransaction
from app.models.fee_ledger import FeePayment, StudentFeeLedger
from app.models.student_lifecycle import StudentProfile
from app.schemas.cashier_pos import CloseHandoverRequest, PosCollectRequest
from app.schemas.fee_ledger import FeePaymentCreate
from app.services.fee_ledger_service import FeeLedgerService
from app.services.school_branding import get_school_profile


DENOMINATION_VALUES = {
    "2000": Decimal("2000.00"),
    "500": Decimal("500.00"),
    "200": Decimal("200.00"),
    "100": Decimal("100.00"),
    "50": Decimal("50.00"),
    "20": Decimal("20.00"),
    "10": Decimal("10.00"),
    "5": Decimal("5.00"),
    "coins": Decimal("1.00"),
}


class PosCashService:

    @staticmethod
    def calculate_denominations_total(denominations: Dict[str, int]) -> Decimal:
        total = Decimal("0.00")
        for key, count in denominations.items():
            cnt = int(count or 0)
            if cnt < 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Denomination count for {key} cannot be negative.",
                )
            if key in DENOMINATION_VALUES:
                total += DENOMINATION_VALUES[key] * cnt
            elif key.isdigit():
                total += Decimal(key) * cnt
            elif key == "coins":
                total += Decimal(cnt)
        return total

    @staticmethod
    async def get_active_session(
        session: AsyncSession,
        tenant_id: str,
        user_id: str,
        for_update: bool = False,
    ) -> Optional[CashierSession]:
        stmt = select(CashierSession).where(
            CashierSession.tenant_id == tenant_id,
            CashierSession.cashier_user_id == user_id,
            CashierSession.status == "OPEN",
        ).order_by(CashierSession.opened_at.desc())
        if for_update:
            stmt = stmt.with_for_update()
        return await session.scalar(stmt)

    @staticmethod
    async def open_session(
        session: AsyncSession,
        tenant_id: str,
        user_id: str,
        cashier_name: str,
        opening_float: Decimal,
    ) -> CashierSession:
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:drawer, 0))"),
            {"drawer": f"pos-drawer:{tenant_id}:{user_id}"},
        )
        active = await PosCashService.get_active_session(session, tenant_id, user_id, for_update=True)
        if active:
            return active

        new_session = CashierSession(
            id=f"pos-{uuid.uuid4().hex[:12]}",
            tenant_id=tenant_id,
            cashier_user_id=user_id,
            cashier_name=cashier_name or "Counter Cashier",
            status="OPEN",
            opening_float=opening_float,
            total_cash_collected=Decimal("0.00"),
            expected_cash=opening_float,
            opened_at=datetime.now(timezone.utc),
        )
        session.add(new_session)
        await session.flush()
        return new_session

    @staticmethod
    async def collect_fee_cash(
        session: AsyncSession,
        tenant_id: str,
        cashier_user_id: str,
        cashier_name: str,
        data: PosCollectRequest,
    ) -> Dict:
        # 1. Verify denominations match amount_tendered
        tendered_calculated = PosCashService.calculate_denominations_total(data.denominations)
        if tendered_calculated != data.amount_tendered:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Denomination total (₹{tendered_calculated}) does not match tendered amount (₹{data.amount_tendered}).",
            )

        if data.amount_tendered < data.amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Tendered amount (₹{data.amount_tendered}) cannot be less than collected fee (₹{data.amount}).",
            )

        change_returned = data.amount_tendered - data.amount

        # 2. Verify ledger belongs to data.student_id in current tenant
        stmt_led_chk = select(StudentFeeLedger.student_id).where(
            StudentFeeLedger.id == data.ledger_id,
            StudentFeeLedger.school_id == tenant_id,
        )
        led_student_id = (await session.execute(stmt_led_chk)).scalar_one_or_none()
        if not led_student_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Fee ledger {data.ledger_id} not found in current tenant.",
            )
        if str(led_student_id) != str(data.student_id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Target ledger {data.ledger_id} does not belong to student {data.student_id}.",
            )

        # 3. Get or initialize cashier drawer with row-level lock
        cashier_drawer = await PosCashService.get_active_session(
            session, tenant_id, cashier_user_id, for_update=True
        )
        if not cashier_drawer:
            cashier_drawer = await PosCashService.open_session(
                session=session,
                tenant_id=tenant_id,
                user_id=cashier_user_id,
                cashier_name=cashier_name,
                opening_float=Decimal("0.00"),
            )

        # 4. Record payment into existing FeeLedger engine
        payment_create = FeePaymentCreate(
            amount=data.amount,
            payment_mode="CASH",
            transaction_ref=f"POS-DRAWER:{cashier_drawer.id}",
            notes=data.notes or "Physical cash POS collection",
        )

        payment, updated_ledger = await FeeLedgerService.record_payment(
            session=session,
            tenant_id=tenant_id,
            ledger_id=data.ledger_id,
            data=payment_create,
            actor_user_id=cashier_user_id,
        )

        # 4. Record POS cash transaction breakdown
        pos_tx = PosCashTransaction(
            id=f"tx-{uuid.uuid4().hex[:12]}",
            tenant_id=tenant_id,
            session_id=cashier_drawer.id,
            payment_id=payment.id,
            student_id=data.student_id,
            ledger_id=data.ledger_id,
            receipt_number=payment.receipt_number,
            amount_due=data.amount,
            amount_tendered=data.amount_tendered,
            change_returned=change_returned,
            denominations=data.denominations,
            created_at=datetime.now(timezone.utc),
        )
        session.add(pos_tx)

        # 5. Update Cashier Drawer balance
        cashier_drawer.total_cash_collected += data.amount
        cashier_drawer.expected_cash = cashier_drawer.opening_float + cashier_drawer.total_cash_collected
        cashier_drawer.updated_at = datetime.now(timezone.utc)

        await session.flush()

        # 6. Fetch student details for instant receipt
        student = await session.scalar(
            select(StudentProfile).where(StudentProfile.id == data.student_id)
        )
        school_profile = await get_school_profile(session, tenant_id)

        return {
            "success": True,
            "receipt_number": payment.receipt_number,
            "payment_id": payment.id,
            "amount_paid": float(data.amount),
            "amount_tendered": float(data.amount_tendered),
            "change_returned": float(change_returned),
            "paid_at": payment.paid_at.isoformat(),
            "student_name": (student.full_name if student and student.full_name else "Student"),
            "admission_number": (student.admission_number if student and student.admission_number else "—"),
            "remaining_balance": float(
                updated_ledger.balance_amount
                if hasattr(updated_ledger, "balance_amount")
                else updated_ledger["balance_amount"]
            ),
            "denominations": data.denominations,
            "session_id": cashier_drawer.id,
            "drawer_expected_cash": float(cashier_drawer.expected_cash),
            "school_profile": school_profile,
        }

    @staticmethod
    async def close_and_handover_session(
        session: AsyncSession,
        tenant_id: str,
        session_id: str,
        supervisor_user_id: str,
        data: CloseHandoverRequest,
        supervisor_role: Optional[str] = None,
    ) -> CashierSession:
        drawer = await session.scalar(
            select(CashierSession).where(
                CashierSession.id == session_id,
                CashierSession.tenant_id == tenant_id,
            ).with_for_update()
        )
        if not drawer:
            raise HTTPException(status_code=404, detail="Cashier drawer session not found.")

        if drawer.status == "CLOSED":
            raise HTTPException(status_code=400, detail="Drawer session is already closed and handed over.")

        # Dual-control: Supervisor must be distinct from the cashier (self-approval prevention)
        if drawer.cashier_user_id == supervisor_user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Dual-control violation: Cashier cannot self-approve their own drawer closeout and handover.",
            )

        # Supervisor role verification
        if supervisor_role and supervisor_role not in ["admin", "super_admin", "principal"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Drawer handover requires supervisor role (admin, super_admin, or principal).",
            )

        counted_calc = PosCashService.calculate_denominations_total(data.closing_denominations)
        if abs(counted_calc - data.closing_cash) > Decimal("0.01"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Closing denomination count (₹{counted_calc}) does not match entered physical cash (₹{data.closing_cash}).",
            )

        drawer.closing_cash = data.closing_cash
        drawer.cash_difference = data.closing_cash - drawer.expected_cash
        drawer.closing_denominations = data.closing_denominations
        drawer.cashier_signature = data.cashier_signature
        drawer.cashier_notes = data.cashier_notes

        drawer.supervisor_user_id = supervisor_user_id
        drawer.supervisor_name = data.supervisor_name
        drawer.supervisor_signature = data.supervisor_signature
        drawer.supervisor_notes = data.supervisor_notes

        drawer.status = "CLOSED"
        drawer.closed_at = datetime.now(timezone.utc)
        drawer.updated_at = datetime.now(timezone.utc)

        await session.flush()
        return drawer

    @staticmethod
    async def list_sessions(
        session: AsyncSession,
        tenant_id: str,
        limit: int = 20,
    ) -> List[CashierSession]:
        stmt = select(CashierSession).where(
            CashierSession.tenant_id == tenant_id
        ).order_by(CashierSession.opened_at.desc()).limit(limit)
        res = await session.execute(stmt)
        return list(res.scalars().all())
