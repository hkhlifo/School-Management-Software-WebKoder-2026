"""Unit tests for 04A outbox processing & school operational eligibility fixes."""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.models.notifications import OutboxStatus as Outbox
from app.models.school import School
from app.models.tenant import TenantStatus
from app.services import notification_outbox_processor as nop_mod
from app.services.email_delivery_provider import SubmissionResult, SubmissionStatus
from app.services.notification_eligibility_engine import NotificationEligibilityEngine
from app.services.notification_outbox_processor import Claim, NotificationOutboxProcessor


def _compile_sql(stmt) -> str:
    return str(stmt.compile(dialect=postgresql.dialect()))


@pytest.mark.asyncio
async def test_check_school_operational_matches_school_id_and_blocks_inactive():
    school_id = "sch-prov-001"
    inactive_school = School(
        id=school_id,
        name="Provisioned School",
        code="PROV-001",
        state="KA",
        district="BLR",
        is_active=False,
    )
    active_tenant = SimpleNamespace(
        id="00000000-0000-0000-0000-000000000101",
        school_id=school_id,
        school_code="PROV-001",
        status=TenantStatus.ACTIVE,
    )

    captured_school_stmts = []

    async def _scalar_inactive(stmt):
        sql = _compile_sql(stmt)
        if "FROM tenants" in sql:
            return active_tenant
        if "FROM schools" in sql:
            captured_school_stmts.append(stmt)
            params = stmt.compile().params
            matched = (
                inactive_school.id in params.values()
                or inactive_school.code in params.values()
            )
            return inactive_school if matched else None
        return None

    session = AsyncMock()
    session.scalar = AsyncMock(side_effect=_scalar_inactive)

    ok, reason, _detail = await NotificationEligibilityEngine._check_school_operational(
        session, school_id
    )
    assert ok is False
    assert reason == "SCHOOL_INACTIVE"
    assert len(captured_school_stmts) == 1
    school_sql = _compile_sql(captured_school_stmts[0])
    assert "schools.id =" in school_sql
    assert "schools.code =" in school_sql
    assert "LIMIT" in school_sql


@pytest.mark.asyncio
async def test_check_school_operational_allows_active_school_matched_by_id():
    school_id = "sch-prov-002"
    active_school = School(
        id=school_id,
        name="Active Provisioned School",
        code="PROV-002",
        state="KA",
        district="BLR",
        is_active=True,
    )

    async def _scalar_active(stmt):
        sql = _compile_sql(stmt)
        if "FROM tenants" in sql:
            return None
        if "FROM schools" in sql:
            params = stmt.compile().params
            if active_school.id in params.values() or active_school.code in params.values():
                return active_school
        return None

    session = AsyncMock()
    session.scalar = AsyncMock(side_effect=_scalar_active)

    ok, reason, _detail = await NotificationEligibilityEngine._check_school_operational(
        session, school_id
    )
    assert ok is True
    assert reason is None


def _make_outbox_row(
    row_id: str,
    *,
    school_id: str,
    attempt_count: int,
    max_attempts: int,
    status: Outbox = Outbox.PENDING,
):
    return SimpleNamespace(
        id=row_id,
        school_id=school_id,
        status=status,
        attempt_count=attempt_count,
        max_attempts=max_attempts,
        available_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        locked_by=None,
        locked_at=None,
        lease_expires_at=None,
        claim_token=None,
        last_error_code=None,
        last_error_message=None,
    )


def _setup_mock_processor(monkeypatch, rows, *, school_id="sch-outbox-unit"):
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    # Simulate autoflush=False: DB-visible statuses only update when flush() is called.
    persisted_statuses = {r.id: r.status for r in rows}
    call_log = []

    session = MagicMock()
    session.info = {}
    session.connection = AsyncMock(return_value=MagicMock())

    async def fake_flush():
        call_log.append("flush")
        for r in rows:
            persisted_statuses[r.id] = r.status

    async def fake_scalar(stmt):
        sql = str(stmt)
        if "FROM notification_outbox" in sql:
            call_log.append("select_outbox")
            for r in rows:
                if persisted_statuses[r.id] == Outbox.PENDING:
                    return r
            return None
        if "clock_timestamp" in sql:
            return now
        return None

    async def fake_scalars(stmt):
        res = MagicMock()
        res.all.return_value = []
        return res

    session.flush = AsyncMock(side_effect=fake_flush)
    session.scalar = AsyncMock(side_effect=fake_scalar)
    session.scalars = AsyncMock(side_effect=fake_scalars)

    class _FakeSessionFactory:
        @asynccontextmanager
        async def begin(self):
            yield session
            # Commit flushes remaining changes at transaction exit
            for r in rows:
                persisted_statuses[r.id] = r.status

    monkeypatch.setenv("ENVIRONMENT", "testing")
    monkeypatch.setattr(nop_mod, "principal_routing_enabled", lambda: False)
    monkeypatch.setattr(nop_mod, "validate_provider_database", AsyncMock())
    monkeypatch.setattr(
        nop_mod,
        "inspect_runtime_db_role",
        AsyncMock(return_value=SimpleNamespace(is_compliant=True)),
    )
    monkeypatch.setattr(nop_mod, "apply_pg_tenant_gucs", AsyncMock())

    provider = MagicMock()
    provider.name = "mock"
    provider.submit = AsyncMock(return_value=SubmissionResult(SubmissionStatus.ACCEPTED))

    processor = NotificationOutboxProcessor(
        _FakeSessionFactory(),
        school_id=school_id,
        worker_id="worker-unit-1",
        provider=provider,
        simulation_database="synthetic_db",
    )
    return processor, session, persisted_statuses, call_log


@pytest.mark.asyncio
async def test_claim_flushes_exhausted_pending_row_and_claims_next_eligible_row(monkeypatch):
    school_id = "sch-outbox-unit"
    exhausted = _make_outbox_row(
        "nout-1-exhausted", school_id=school_id, attempt_count=3, max_attempts=3
    )
    eligible = _make_outbox_row(
        "nout-2-eligible", school_id=school_id, attempt_count=0, max_attempts=3
    )

    ctx = bind_tenant_context(None, school_id)
    try:
        processor, session, persisted_statuses, call_log = _setup_mock_processor(
            monkeypatch, [exhausted, eligible], school_id=school_id
        )

        claim = await processor.claim()

        assert isinstance(claim, Claim)
        assert claim.event_id == "nout-2-eligible"
        assert exhausted.status == Outbox.FAILED
        assert exhausted.last_error_code == "ATTEMPTS_EXHAUSTED"
        assert exhausted.claim_token is None
        assert persisted_statuses["nout-1-exhausted"] == Outbox.FAILED
        assert eligible.status == Outbox.PROCESSING
        assert eligible.attempt_count == 1
        assert eligible.claim_token == claim.token
        # Verify flush occurred between the first select (exhausted row) and second select (eligible row)
        assert call_log == ["select_outbox", "flush", "select_outbox"]
        assert session.flush.await_count == 1
    finally:
        reset_tenant_context(ctx)


@pytest.mark.asyncio
async def test_run_does_not_abort_early_when_head_pending_row_is_exhausted(monkeypatch):
    school_id = "sch-outbox-unit"
    exhausted = _make_outbox_row(
        "nout-head-exhausted", school_id=school_id, attempt_count=5, max_attempts=5
    )
    eligible = _make_outbox_row(
        "nout-tail-eligible", school_id=school_id, attempt_count=1, max_attempts=5
    )

    ctx = bind_tenant_context(None, school_id)
    try:
        processor, _session, persisted_statuses, _call_log = _setup_mock_processor(
            monkeypatch, [exhausted, eligible], school_id=school_id
        )
        prepared_event_ids = []

        async def fake_prepare(claim: Claim):
            prepared_event_ids.append(claim.event_id)
            return None

        monkeypatch.setattr(processor, "prepare", AsyncMock(side_effect=fake_prepare))

        claimed_count = await processor.run(limit=10)

        assert claimed_count == 1
        assert prepared_event_ids == ["nout-tail-eligible"]
        assert persisted_statuses["nout-head-exhausted"] == Outbox.FAILED
        assert persisted_statuses["nout-tail-eligible"] == Outbox.PROCESSING
    finally:
        reset_tenant_context(ctx)


@pytest.mark.asyncio
async def test_claim_returns_none_when_only_exhausted_rows_exist(monkeypatch):
    school_id = "sch-outbox-unit"
    exhausted = _make_outbox_row(
        "nout-only-exhausted", school_id=school_id, attempt_count=3, max_attempts=3
    )

    ctx = bind_tenant_context(None, school_id)
    try:
        processor, session, persisted_statuses, call_log = _setup_mock_processor(
            monkeypatch, [exhausted], school_id=school_id
        )

        claim = await processor.claim()

        assert claim is None
        assert persisted_statuses["nout-only-exhausted"] == Outbox.FAILED
        assert exhausted.last_error_code == "ATTEMPTS_EXHAUSTED"
        assert call_log == ["select_outbox", "flush", "select_outbox"]
        assert session.flush.await_count == 1
    finally:
        reset_tenant_context(ctx)
