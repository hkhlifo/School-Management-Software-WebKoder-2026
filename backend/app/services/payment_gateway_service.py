import hashlib
import hmac
import os
import uuid
from decimal import Decimal
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fee_ledger import FeePayment


class PaymentGatewayService:
    """
    Sign internal payment orders and verify configured capture attestations.
    """

    @staticmethod
    def _get_signing_secret() -> str:
        secret = (os.getenv("PAYMENT_GATEWAY_SECRET") or "").strip()
        if len(secret) < 32:
            raise HTTPException(503, "Online payment verification is unavailable.")
        return secret

    @classmethod
    def create_payment_order(
        cls,
        school_id: str,
        student_id: str,
        ledger_id: str,
        amount: Decimal,
    ) -> Dict[str, Any]:
        """
        Creates a signed payment order for a specific student fee ledger obligation.
        """
        order_id = f"ord_{uuid.uuid4().hex[:16]}"
        amount_str = f"{amount:.2f}"
        raw_msg = f"{order_id}:{school_id}:{student_id}:{ledger_id}:{amount_str}"

        secret = cls._get_signing_secret()
        order_token = hmac.new(
            secret.encode("utf-8"),
            raw_msg.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        return {
            "order_id": order_id,
            "order_token": order_token,
            "amount": float(amount),
            "currency": "INR",
            "school_id": school_id,
            "student_id": student_id,
            "ledger_id": ledger_id,
        }

    @classmethod
    async def verify_gateway_payment(
        cls,
        session: AsyncSession,
        school_id: str,
        student_id: str,
        ledger_id: str,
        amount: Decimal,
        gateway_order_id: Optional[str],
        gateway_payment_id: Optional[str],
        gateway_signature: Optional[str],
    ) -> str:
        """
        Validate a capture attestation and reserve its reference for this transaction.
        Raises HTTPException if proof is missing, forged, or replayed.
        Returns the normalized payment reference string to persist.
        """
        order_id_clean = (gateway_order_id or "").strip()
        payment_id_clean = (gateway_payment_id or "").strip()
        sig_clean = (gateway_signature or "").strip().lower()

        if not order_id_clean or not payment_id_clean or not sig_clean:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unverified online payment: Authoritative gateway order ID, payment ID, and cryptographic verification signature are required.",
            )

        if len(order_id_clean) > 100 or len(payment_id_clean) > 100 or len(sig_clean) != 64:
            raise HTTPException(400, "Invalid payment capture proof.")
        if any("|" in value for value in (order_id_clean, payment_id_clean, school_id, student_id, ledger_id)):
            raise HTTPException(400, "Invalid payment capture scope.")
        message = f"{order_id_clean}|{payment_id_clean}|{amount:.2f}|{school_id}|{student_id}|{ledger_id}"
        expected = hmac.new(cls._get_signing_secret().encode(), message.encode(), hashlib.sha256).hexdigest()
        if not sig_clean.isascii() or not hmac.compare_digest(sig_clean, expected):
            raise HTTPException(400, "Invalid gateway signature.")

        # One reference can settle a whole batch. Serialize the check across different ledgers.
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:capture, 0))"),
            {"capture": f"fee-capture:{school_id}:{payment_id_clean}"},
        )
        existing = await session.scalar(select(FeePayment.id).where(
            FeePayment.tenant_id == school_id,
            FeePayment.transaction_ref == payment_id_clean,
        ).limit(1))
        if existing is not None:
            raise HTTPException(409, "This payment capture has already been recorded.")
        return payment_id_clean
