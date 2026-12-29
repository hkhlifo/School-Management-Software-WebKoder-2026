"""A fee record with no itemised breakdown shows its real amount and due date, never invented terms."""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.api.v1.parent import fees as parent_fees
from app.api.v1.student import fees as student_fees


def fee_record(total, paid, due_in_days):
    return SimpleNamespace(
        id="ledger-1",
        tenant_id="school-1",
        fee_structure_id=None,
        total_amount=Decimal(total),
        paid_amount=Decimal(paid),
        due_date=date.today() + timedelta(days=due_in_days),
        last_payment_date=None,
        payments=[],
    )


async def shown_to_parent(record, monkeypatch):
    return await parent_fees._build_ward_installments(None, record)


async def shown_to_student(record, monkeypatch):
    student = SimpleNamespace(
        id="student-1", admission_number="A-1", full_name="Asha", current_academic_year_id="ay-1"
    )

    async def resolve(*_args):
        return student, None

    async def no_sync(**_kwargs):
        return None

    class Session:
        async def execute(self, _statement):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: record))

    monkeypatch.setattr(student_fees, "_resolve_student_and_enrollment", resolve)
    monkeypatch.setattr(student_fees.FeeLedgerService, "auto_sync_enrollments_to_ledgers", no_sync)
    reply = await student_fees.get_student_fee_ledger(
        academic_year_id=None,
        current_user={"user_id": "user-1", "school_id": "school-1"},
        session=Session(),
    )
    return reply["installments"]


@pytest.mark.asyncio
@pytest.mark.parametrize("shown", [shown_to_parent, shown_to_student])
@pytest.mark.parametrize(
    "paid, due_in_days, expected",
    [("0", 60, "PENDING"), ("12500", 60, "PARTIAL"), ("12500", -1, "OVERDUE"), ("30000", -1, "PAID")],
)
async def test_shows_the_recorded_amount_and_due_date(shown, paid, due_in_days, expected, monkeypatch):
    record = fee_record("30000", paid, due_in_days)
    (entry,) = await shown(record, monkeypatch)
    assert entry["status"] == expected
    assert entry["is_overdue"] is (expected == "OVERDUE")
    assert entry["due_date"] == record.due_date.isoformat()
    assert (entry["amount_due"], entry["amount_paid"]) == (30000.0, float(paid))
    assert entry["balance_amount"] == 30000.0 - float(paid)
    assert entry["installment_id"].split(":")[0] == record.id  # payments find the record this way


@pytest.mark.asyncio
@pytest.mark.parametrize("shown", [shown_to_parent, shown_to_student])
async def test_no_fees_means_no_entries(shown, monkeypatch):
    assert await shown(fee_record("0", "0", 60), monkeypatch) == []
