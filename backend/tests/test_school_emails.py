"""School emails (migration 024) and the live worker, end to end on disposable PostgreSQL. No AWS access.

Everything the worker does runs under a login with exactly the grants in WORKER_ROLE_SQL_TEMPLATE.
"""

import asyncio
from collections import Counter
from contextlib import asynccontextmanager, contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import os
import sys
import uuid

import asyncpg
from fastapi import FastAPI, HTTPException
import httpx
import pytest
import pytest_asyncio
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.v1.admin import communication_settings, school_communications
from app.api.v1.parent import preferences
from app.api.v1.parent.deps import require_parent
from app.api.v1.teacher import attendance as teacher_attendance
from app.api.v1.teacher.deps import require_teacher
from app.cli import email_go_live_check
from app.core import config
from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.db.runtime_security import WORKER_ROLE_SQL_TEMPLATE
from app.db.session import get_db_session
from app.models.academic import Subject
from app.models.fee_ledger import StudentFeeLedger
from app.models.notifications import SchoolSenderIdentity, SchoolSesBinding, SchoolSesIdentity
from app.models.portal_extensions import Homework
from app.models.principal import ClassTeacherAssignment, StudentAssessmentMark
from app.models.school_communications import ReversalKind
from app.schemas.fee_ledger import FeeDueDateConfirm, FeePaymentCreate
from app.services.fee_ledger_service import FeeLedgerService
from app.services.fee_payment_reversal import reverse_payment
from app.services.notification_outbox_processor import NotificationOutboxProcessor
from app.services.school_emails import cancel_queued, homework_snapshot, queue_fanout, queue_homework
from app.services.ses_provider import SesEmailDeliveryProvider, SesReadiness
from app.services.ses_sender_service import SesProvisioner
from app.services.sns_verification import SnsVerificationError
from app.workers import ses_dispatch
from test_ses_outbox_dispatch import SETTINGS, FakeSendClient
from test_ses_sender_management import FakeDns, FakeSesAdmin
from test_verification_reminders_and_eligibility import (
    _add_student_and_guardian,
    _base_admin_pg_url,
    _bind_gucs,
    _build_db_url,
    _seed_school_bundle,
    rem_pg_env,  # noqa: F401  (module fixture)
)

needs_database = pytest.mark.skipif(not os.getenv("TEST_POSTGRES_ADMIN_URL"), reason="Requires disposable PostgreSQL")
pytestmark = pytest.mark.asyncio(loop_scope="module")
TODAY = date.today()
COMMS = "/admin/communications"


class School:
    """One seeded school: a parent with two children, a verified sender and every email type on."""

    def __init__(self, env, worker_sessions, code):
        self.env, self.worker_sessions, self.code = env, worker_sessions, code
        self.sessions = async_sessionmaker(
            env["session_factory"].kw["bind"], expire_on_commit=False, autoflush=False,  # as in app.db.session
        )
        self.ses = FakeSendClient()

    async def sql(self, statement, *args):
        conn = await asyncpg.connect(self.env["mig_pg_url"])
        try:
            async with conn.transaction():
                await conn.execute("SELECT set_config('app.bypass_rls', 'true', true)")
                return await conn.fetch(statement, *args)
        finally:
            await conn.close()

    async def seed(self):
        url, code = self.env["mig_pg_url"], self.code
        bundle = await _seed_school_bundle(url, school_code=code, school_name=f"School {code}")
        self.tenant, self.admin, self.year = bundle["tenant_uuid"], bundle["admin_user_id"], bundle["ay_id"]
        self.klass, self.section = bundle["cls_id"], bundle["sec_id"]
        first = await _add_student_and_guardian(
            url, bundle, adm_no=f"{code}-1", guardian_email=f"parent@{code}.example", email_verified=True,
            with_user_account=True,
        )
        second = await _add_student_and_guardian(url, bundle, adm_no=f"{code}-2", guardian_email=None)
        self.parent, self.students = first["user_id"], [first["student_id"], second["student_id"]]
        sibling = str(uuid.uuid4())
        await self.sql(
            "INSERT INTO guardian_relationships (id, school_id, guardian_profile_id, student_id, relationship_type, "
            "is_primary_contact, verification_status, status, is_primary_guardian, has_pickup_permission, "
            "is_financial_payer, access_status, created_at, updated_at) VALUES ($1, $2, $3, $4, 'MOTHER', FALSE, "
            "'OTP_VERIFIED', 'ACTIVE', FALSE, TRUE, TRUE, 'ACTIVE', NOW(), NOW())",
            sibling, code, first["guardian_profile_id"], self.students[1],
        )
        extra = ["VIEW_MARKS", "VIEW_TIMETABLE", "VIEW_FEES"]
        for relationship, codes in (
            (first["relationship_id"], extra), (sibling, ["RECEIVE_NOTIFICATIONS", "VIEW_ATTENDANCE", *extra]),
        ):
            await self.sql(
                "INSERT INTO guardian_permissions (id, school_id, guardian_relationship_id, permission_code, "
                "granted_at, created_at, updated_at) SELECT 'gpt-' || md5(random()::text), $1, $2, c, NOW(), NOW(), "
                "NOW() FROM unnest($3::text[]) c", code, relationship, codes,
            )
        await self.sql(
            "UPDATE school_notification_settings SET late_alerts_enabled = TRUE, homework_alerts_enabled = TRUE, "
            "exam_alerts_enabled = TRUE, result_alerts_enabled = TRUE, "
            "metadata_json = '{\"email_verification\": {\"auto_external_dispatch_enabled\": true}}', "
            "fee_reminder_schedule = '{\"before_days\": [7, 3, 1], \"after_days\": [1, 7], \"send_hour\": 0}' "
            "WHERE school_id = $1", code,
        )
        now = datetime.now(timezone.utc)
        async with self.session() as session:
            session.add(SchoolSesBinding(
                id=f"sesb-{code}", school_id=code, aws_account_id=SETTINGS.expected_account_id, region=SETTINGS.region,
                tenant_name=f"wk-{code}", configuration_set_name=SETTINGS.configuration_set, sending_status="ENABLED",
                is_active=True,
            ))
            await session.flush()
            session.add(SchoolSesIdentity(
                id=f"sesi-{code}", school_id=code, binding_id=f"sesb-{code}", identity_name=f"{code}.example",
                ownership_token="t" * 32, dkim_tokens=[], ownership_verified_at=now, associated_at=now,
            ))
            await session.flush()
            session.add_all([
                SchoolSenderIdentity(
                    id=f"ssi-{code}", school_id=code, channel="EMAIL", display_name=f"School {code}",
                    from_email=f"office@{code}.example", domain=f"{code}.example", verification_status="VERIFIED",
                    verified_at=now, is_default=True, ses_identity_id=f"sesi-{code}",
                ),
                Subject(id=f"sub-{code}", school_id=code, name="Mathematics", code="MATH"),
                ClassTeacherAssignment(
                    school_id=code, session_id=self.year, section_id=self.section, teacher_id=self.admin,
                ),
            ])
        return self

    @contextmanager
    def context(self):
        token = bind_tenant_context(self.tenant, self.code)
        try:
            yield self
        finally:
            reset_tenant_context(token)

    @asynccontextmanager
    async def session(self):
        with self.context():
            async with self.sessions() as session:
                session.info["tenant_school_id"] = self.code
                await _bind_gucs(session)
                yield session
                await session.commit()

    async def call(self, method, path, **kwargs):
        app = FastAPI()
        app.include_router(communication_settings.router, prefix="/admin")
        app.include_router(school_communications.router, prefix="/admin")
        app.include_router(preferences.router, prefix="/parent")
        app.include_router(teacher_attendance.router, prefix="/teacher")

        async def db():
            async with self.session() as session:
                yield session

        staff = communication_settings.SchoolStaff(school=self.code, user_id=self.admin)
        app.dependency_overrides.update({
            get_db_session: db,
            communication_settings.school_staff: lambda: staff,
            require_teacher: lambda: {"user_id": self.admin, "school_id": self.code},
            require_parent: lambda: {"user_id": self.parent, "school_id": self.code, "role": "parent"},
        })
        with self.context():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                return await client.request(method, path, **kwargs)

    def processor(self):
        return NotificationOutboxProcessor(
            self.worker_sessions, school_id=self.code, worker_id="worker-test",
            provider=SesEmailDeliveryProvider(SETTINGS, client=self.ses),
            simulation_database=make_url(self.env["run_pg_url"]).database,
        )

    async def produce(self):
        with self.context():
            while await self.processor().produce():
                pass

    async def send(self):
        """Send what is due. Returns how many of each template went out."""
        async def done():
            return Counter(row["t"] for row in await self.sql(
                "SELECT payload_json->>'template' AS t FROM notification_outbox "
                "WHERE school_id = $1 AND event_type = 'SCHOOL_EMAIL' AND status = 'PROCESSED'", self.code,
            ))
        before = await done()
        with self.context():
            while await self.processor().run(limit=100):
                pass
        return dict(await done() - before)

    async def deliver(self):
        """Skip the waiting time, then expand and send everything."""
        await self.sql(
            "UPDATE notification_outbox SET available_at = NOW() - INTERVAL '1 minute' "
            "WHERE school_id = $1 AND status = 'PENDING'", self.code,
        )
        await self.produce()
        return await self.send()

    def last(self):
        content = self.ses.requests[-1]["Content"]["Simple"]
        return content["Subject"]["Data"], content["Body"]["Text"]["Data"], content["Body"]["Html"]["Data"]

    async def outbox(self, template):
        return [(r["status"], r["last_error_code"]) for r in await self.sql(
            "SELECT status, last_error_code FROM notification_outbox WHERE school_id = $1 "
            "AND event_type = 'SCHOOL_EMAIL' AND payload_json->>'template' = $2 ORDER BY created_at", self.code, template,
        )]


async def _migrate(env, *args):
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-B", "-m", "app.db.run_migrations", *args,
        env={
            **os.environ, "DATABASE_URL": env["run_pg_url"],
            "MIGRATION_DATABASE_URL": env["mig_pg_url"].replace("postgresql://", "postgresql+asyncpg://", 1),
        },
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    output, _ = await process.communicate()
    return process.returncode, output.decode()


@needs_database
async def test_migration_024_can_be_undone_and_applied_again(rem_pg_env):  # noqa: F811
    url = rem_pg_env["mig_pg_url"]
    bundle = await _seed_school_bundle(url, school_code="wk-mig", school_name="Migration school")
    students = [
        (await _add_student_and_guardian(url, bundle, adm_no=f"M-{n}", guardian_email=None))["student_id"]
        for n in range(2)
    ]
    code, output = await _migrate(rem_pg_env, "--revert", "024_school_communications")
    assert code == 0, output
    conn = await asyncpg.connect(url)
    try:
        await conn.execute("SELECT set_config('app.bypass_rls', 'true', false)")
        assert await conn.fetchval("SELECT to_regclass('public.exam_schedules')") is None
        for student, due in zip(students, (date(2026, 12, 31), date(2026, 11, 15))):
            await conn.execute(
                "INSERT INTO student_fee_ledgers (id, tenant_id, student_id, academic_year_id, total_amount, "
                "paid_amount, status, due_date, created_at, updated_at) "
                "VALUES ($1, 'wk-mig', $2, $3, 100, 0, 'UNPAID', $4, NOW(), NOW())",
                f"mig-{due.month}", student, bundle["ay_id"], due,
            )
        code, output = await _migrate(rem_pg_env)
        assert code == 0, output
        secured = await conn.fetch(
            "SELECT relname, relrowsecurity AND relforcerowsecurity AS forced, "
            "(SELECT count(*) FROM pg_trigger t WHERE t.tgrelid = c.oid AND NOT t.tgisinternal) AS triggers "
            "FROM pg_class c WHERE relname = ANY($1)",
            ["exam_schedules", "exam_schedule_papers", "result_publications", "fee_payment_reversals"],
        )
        assert len(secured) == 4 and all(row["forced"] and row["triggers"] for row in secured)
        confirmed = {r["id"]: r["due_date_confirmed"] for r in await conn.fetch("SELECT * FROM student_fee_ledgers")}
        assert confirmed == {"mig-12": False, "mig-11": True}
        # The recreated tables need the API login's grants again.
        await conn.execute(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON exam_schedules, exam_schedule_papers, result_publications, "
            f"fee_payment_reversals TO \"{rem_pg_env['run_role']}\""
        )
    finally:
        await conn.close()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def schools(rem_pg_env):  # noqa: F811
    role, password = f"wk_worker_{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
    database = make_url(rem_pg_env["mig_pg_url"]).database
    admin = await asyncpg.connect(_build_db_url(_base_admin_pg_url(), database))
    await admin.execute(
        WORKER_ROLE_SQL_TEMPLATE.replace("sms_notification_worker", role).replace("<STRONG_WORKER_PASSWORD>", password)
    )
    url = make_url(rem_pg_env["run_pg_url"]).set(drivername="postgresql+asyncpg", username=role, password=password)
    engine = create_async_engine(url)
    sessions = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    try:
        yield [await School(rem_pg_env, sessions, code).seed() for code in ("wk-a", "wk-b")]
    finally:
        await engine.dispose()
        await admin.execute(f'DROP OWNED BY "{role}"; DROP ROLE "{role}"')
        await admin.close()


def _ledger(school, id_, student, days, **values):
    return StudentFeeLedger(**{
        "id": id_, "tenant_id": school.code, "student_id": student, "academic_year_id": school.year,
        "total_amount": Decimal("1000"), "paid_amount": Decimal("0"), "due_date": TODAY + timedelta(days=days),
        "due_date_confirmed": True, **values,
    })


async def _rescan(school):
    await school.sql("DELETE FROM notification_outbox WHERE school_id = $1 AND event_type = 'FEE_EMAIL_SCAN'", school.code)


@needs_database
async def test_fee_reminders_follow_the_schedule_and_the_ledger(schools):
    school = schools[0]
    async with school.session() as session:
        session.add_all([
            _ledger(school, "fee-1", school.students[0], 3),
            _ledger(school, "fee-2", school.students[1], -2, due_date_confirmed=False),
        ])
    assert await school.deliver() == {"FEE_UPCOMING": 1}  # the unconfirmed ledger stays silent
    subject, text, _ = school.last()
    assert "Student wk-a-1" in subject and "₹1,000.00" in text and "/parent/preferences" in text
    assert school.ses.requests[-1]["TenantName"] == "wk-wk-a"

    await _rescan(school)
    assert await school.deliver() == {}  # one reminder per step

    async with school.session() as session:
        result = await FeeLedgerService.confirm_due_date(
            session, school.code, FeeDueDateConfirm(academic_year_id=school.year, due_date=TODAY + timedelta(days=3)),
            school.admin,
        )
    assert result["needs_amount"] == 1  # a made-up amount is never confirmed in bulk

    await school.sql("UPDATE student_fee_ledgers SET due_date_confirmed = TRUE WHERE id = 'fee-2'")
    await _rescan(school)
    await school.produce()
    await school.sql("UPDATE student_fee_ledgers SET paid_amount = total_amount WHERE id = 'fee-2'")
    assert await school.send() == {}
    assert await school.outbox("FEE_OVERDUE") == [("CANCELLED", "FEE_SETTLED")]


@needs_database
async def test_receipt_refund_and_repeated_payment(schools):
    school, payment = schools[0], FeePaymentCreate(amount=Decimal("400"), payment_mode="UPI", transaction_ref="TXN-1")
    async with school.session() as session:
        receipt, _ = await FeeLedgerService.record_payment(session, school.code, "fee-1", payment, school.admin)
    with pytest.raises(HTTPException) as repeated:
        async with school.session() as session:
            await FeeLedgerService.record_payment(session, school.code, "fee-1", payment, school.admin)
    assert repeated.value.status_code == 409
    assert await school.deliver() == {"PAYMENT_RECEIPT": 1}
    _, text, _ = school.last()
    assert "₹400.00" in text and "TXN-1" in text and receipt.receipt_number in text

    async def refund():
        async with school.session() as session:
            await reverse_payment(
                session, school.code, receipt.id, kind=ReversalKind.REFUND, reason="Paid twice", reference="REF-9",
                actor_id=school.admin,
            )
    await refund()
    assert await school.deliver() == {"PAYMENT_REVERSED": 1}
    assert "refunded" in school.last()[1] and "Paid twice" not in school.last()[1]
    assert (await school.sql("SELECT paid_amount FROM student_fee_ledgers WHERE id = 'fee-1'"))[0][0] == 0
    with pytest.raises(HTTPException) as again:
        await refund()
    assert again.value.status_code == 409


@needs_database
async def test_finalized_register_sends_absent_and_late_alerts(schools):
    school = schools[0]
    register = {"section_id": school.section, "target_date": TODAY.isoformat()}
    records = [{"student_id": s, "status": state} for s, state in zip(school.students, ("ABSENT", "LATE"))]
    saved = await school.call("POST", "/teacher/attendance/submit", json={**register, "records": records})
    assert saved.status_code == 200, saved.text
    assert await school.deliver() == {}  # a draft register tells nobody
    sheet = (await school.call("GET", "/teacher/attendance/sheet", params=register)).json()["data"]
    done = await school.call(
        "POST", "/teacher/attendance/finalize", json={**register, "register_updated_at": sheet["register_updated_at"]},
    )
    assert done.status_code == 200, done.text
    assert await school.deliver() == {"ATTENDANCE_ABSENCE": 1, "ATTENDANCE_LATE": 1}
    assert await school.deliver() == {}


async def _homework(school, title):
    async with school.session() as session:
        homework = Homework(
            school_id=school.code, session_id=school.year, section_id=school.section, offering_id=f"sub-{school.code}",
            teacher_id=school.admin, title=title, description="Questions 1 to 10", assigned_date=TODAY,
            due_date=TODAY + timedelta(days=2), max_marks=10,
        )
        session.add(homework)
        await session.flush()
        await queue_homework(session, homework, "HOMEWORK_ASSIGNED", school.admin)
    return homework.id


@needs_database
async def test_homework_changes_and_parent_preferences(schools):
    school = schools[0]
    homework_id = await _homework(school, "Fractions")
    assert await school.deliver() == {"HOMEWORK_ASSIGNED": 2}  # one per child
    assert "Mathematics" in school.last()[1]
    async with school.session() as session:
        homework = await session.get(Homework, homework_id)
        homework.title, homework.notification_revision = "Decimals", homework.notification_revision + 1
        await session.flush()
        await queue_homework(session, homework, "HOMEWORK_UPDATED", school.admin)
    assert await school.deliver() == {"HOMEWORK_UPDATED": 2}
    async with school.session() as session:
        homework = await session.get(Homework, homework_id)
        snapshot, revision = await homework_snapshot(session, homework), str(homework.notification_revision)
        await session.delete(homework)
        await session.flush()
        await cancel_queued(session, school.code, "homework", homework_id)
        await queue_fanout(
            session, school.code, "HOMEWORK_CANCELLED", homework_id, revision=revision, actor_id=school.admin,
            only_earlier=True, snapshot=snapshot,
        )
    assert await school.deliver() == {"HOMEWORK_CANCELLED": 2}

    for enabled, expected in ((False, {}), (True, {"HOMEWORK_ASSIGNED": 2})):
        saved = await school.call("PUT", "/parent/email-preferences", json={"enabled": {"HOMEWORK": enabled}})
        assert saved.status_code == 200, saved.text
        await _homework(school, f"Preference {enabled}")
        assert await school.deliver() == expected


@needs_database
async def test_exam_schedule_publish_change_cancel_and_isolation(schools):
    school, other = schools
    body = {
        "academic_year_id": school.year, "class_id": school.klass, "title": "Unit test",
        "papers": [{
            "subject_id": f"sub-{school.code}", "exam_date": (TODAY + timedelta(days=5)).isoformat(),
            "start_time": "10:00", "end_time": "12:00", "room": "4",
        }],
    }
    draft = await school.call("POST", f"{COMMS}/exam-schedules", json=body)
    assert draft.status_code == 201, draft.text
    path = f"{COMMS}/exam-schedules/{draft.json()['id']}"
    assert await school.deliver() == {}
    assert (await other.call("POST", f"{path}/publish")).status_code == 404
    assert (await other.call("GET", f"{COMMS}/exam-schedules")).json() == []

    assert (await school.call("POST", f"{path}/publish")).status_code == 200
    assert await school.deliver() == {"EXAM_SCHEDULE_PUBLISHED": 2}
    assert "10:00 to 12:00: Mathematics (4)" in school.last()[1]
    body["papers"][0]["start_time"] = "11:00"
    assert (await school.call("PUT", path, json=body)).status_code == 200
    assert await school.deliver() == {"EXAM_SCHEDULE_UPDATED": 2}
    assert (await school.call("POST", f"{path}/cancel")).status_code == 200
    assert await school.deliver() == {"EXAM_SCHEDULE_CANCELLED": 2}
    assert (await school.call("DELETE", path)).status_code == 409


@needs_database
async def test_results_are_announced_without_marks(schools):
    school = schools[0]
    async with school.session() as session:
        session.add(StudentAssessmentMark(
            school_id=school.code, session_id=school.year, section_id=school.section, student_id=school.students[0],
            offering_id=f"sub-{school.code}", term_name="Term 1", marks_obtained=Decimal("87.25"),
        ))
    scope = {"academic_year_id": school.year, "section_id": school.section, "term_name": "Term 1"}
    published = await school.call("POST", f"{COMMS}/results/publish", json=scope)
    assert published.status_code == 200, published.text
    assert (await school.call("POST", f"{COMMS}/results/{published.json()['id']}/withdraw")).status_code == 200
    assert await school.deliver() == {}
    assert (await school.call("POST", f"{COMMS}/results/publish", json=scope)).json()["already_published"] is False
    assert await school.deliver() == {"RESULT_PUBLISHED": 1}
    assert not any("87.25" in part for part in school.last())


def _announcement(title, **values):
    return {
        "title": title, "content": "Bring a <script>alert(1)</script> hat", "target_audience": "PARENTS",
        "send_email": True, "request_key": uuid.uuid4().hex, **values,
    }


@needs_database
async def test_announcements_templates_and_isolation(schools):
    school, other = schools
    bad = {"subject": "{{password}}", "body": "x"}
    assert (await school.call("PUT", f"{COMMS}/templates/ANNOUNCEMENT", json=bad)).status_code == 422
    wording = {"subject": "Notice: {{announcement_title}}", "body": "{{announcement_body}}\n\n{{sender_name}}"}
    assert (await school.call("POST", f"{COMMS}/templates/ANNOUNCEMENT/preview", json=wording)).status_code == 200
    saved = await school.call("PUT", f"{COMMS}/templates/ANNOUNCEMENT", json=wording)
    assert saved.status_code == 200, saved.text

    body = _announcement("Sports day")
    first, second = [await school.call("POST", f"{COMMS}/announcements", json=body) for _ in range(2)]
    assert first.status_code == second.status_code == 201, first.text
    assert first.json()["id"] == second.json()["id"]
    assert await school.deliver() == {"ANNOUNCEMENT": 1}  # one email for a family with two children
    subject, _, html = school.last()
    assert subject == "Notice: Sports day" and "<script>" not in html and "&lt;script&gt;" in html

    later = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    planned = (await school.call("POST", f"{COMMS}/announcements", json=_announcement("Later", publish_at=later))).json()
    await school.produce()
    assert planned["status"] == "SCHEDULED" and await school.send() == {}
    cancel = f"{COMMS}/announcements/{planned['id']}/cancel"
    assert (await other.call("POST", cancel)).status_code == 404
    assert (await school.call("POST", cancel)).json()["status"] == "CANCELLED"
    assert await school.deliver() == {}

    assert (await other.call("GET", f"{COMMS}/announcements")).json() == []
    assert (await other.call("GET", f"{COMMS}/emails")).json() == []
    assert not any(t["is_custom"] for t in (await other.call("GET", f"{COMMS}/templates")).json())


async def _set(school, column, value):
    await school.sql(f"UPDATE school_notification_settings SET {column} = $2 WHERE school_id = $1", school.code, value)


@needs_database
async def test_limits_quiet_hours_and_retry(schools):
    school = schools[0]
    settings = (await school.call("GET", f"{COMMS}/settings")).json()
    update = {k: settings[k] for k in communication_settings.SettingsUpdate.model_fields}
    assert (await school.call("PUT", f"{COMMS}/settings", json={**update, "quiet_hours_start": "21:00"})).status_code == 422
    assert (await school.call("PUT", f"{COMMS}/settings", json=update)).status_code == 200

    assert (await school.call("POST", f"{COMMS}/announcements", json=_announcement("Held back"))).status_code == 201
    await _set(school, "daily_email_limit", 0)
    assert await school.deliver() == {}
    await _set(school, "daily_email_limit", None)
    await _set(school, "quiet_hours_start", "00:00")
    await _set(school, "quiet_hours_end", "23:59")
    assert await school.deliver() == {}
    await _set(school, "quiet_hours_start", None)
    await _set(school, "quiet_hours_end", None)

    await school.sql("UPDATE school_ses_bindings SET sending_status = 'DISABLED' WHERE school_id = $1", school.code)
    assert await school.deliver() == {}
    failed = (await school.call("GET", f"{COMMS}/emails", params={"status": "FAILED"})).json()
    assert [(row["reason"], row["can_retry"]) for row in failed] == [("SENDER_NOT_READY", True)]
    await school.sql("UPDATE school_ses_bindings SET sending_status = 'ENABLED' WHERE school_id = $1", school.code)
    assert (await school.call("POST", f"{COMMS}/retry", json={})).json() == {"retried": 1}
    assert await school.deliver() == {"ANNOUNCEMENT": 1}


def _verified_ses(school):
    admin, domain, prefix = FakeSesAdmin(), f"{school.code}.example", "arn:aws:ses:ap-south-1:123456789012:"
    admin.tenants[f"wk-{school.code}"] = "ENABLED"
    admin.identities[domain] = {"verified": True, "status": "SUCCESS", "dkim": "SUCCESS", "tokens": ["a", "b", "c"]}
    admin.associations[f"wk-{school.code}"] = {
        f"{prefix}identity/{domain}", f"{prefix}configuration-set/{SETTINGS.configuration_set}",
    }
    return SesProvisioner(SETTINGS, admin)


@needs_database
async def test_live_worker_pass_isolates_failures_and_stops_a_lost_sender(schools, monkeypatch, tmp_path):
    school = schools[0]
    monkeypatch.setenv("SES_LIVE_SENDING", "1")  # the SES client below is still the fake one
    monkeypatch.setenv("SES_WORKER_HEARTBEAT_FILE", str(tmp_path / "beat"))
    monkeypatch.setattr("app.db.session.AsyncSessionLocal", school.worker_sessions)
    dns = FakeDns()
    dns.records[f"_webkoder-ses.{school.code}.example"] = [f"webkoder-ses-verification={'t' * 32}"]
    monkeypatch.setattr(ses_dispatch, "PublicDnsResolver", lambda: dns)

    async def one_pass(checks, **options):
        report = ses_dispatch.PassReport()
        await ses_dispatch.run_once(
            SesEmailDeliveryProvider(SETTINGS, client=school.ses), {school.tenant: school.code}, report,
            **{"batch": 20, "budget": 20, "provisioner": _verified_ses(school), "sender_checks": checks, **options},
        )
        return report

    async def announce(title):
        response = await school.call("POST", f"{COMMS}/announcements", json=_announcement(title))
        return response.status_code

    assert await announce("Live one") == 201
    sent = len(school.ses.requests)
    assert (await one_pass({}, stop=lambda: True)).claimed == 0
    assert (await one_pass({}, budget=0)).claimed == 0
    report = await one_pass({})
    assert (report.claimed, report.failures, len(school.ses.requests)) == (1, 0, sent + 1)
    assert ses_dispatch.is_alive()

    assert await announce("Live two") == 201
    with monkeypatch.context() as broken:
        broken.setattr(NotificationOutboxProcessor, "recheck_senders", lambda *_: 1 / 0)
        report = await one_pass({school.code: float("inf")})
        assert (report.claimed, report.failures) == (1, 0)

    async def fail(*_):
        raise RuntimeError("DNS library failed")

    assert await announce("Live three") == 201
    with monkeypatch.context() as broken:
        broken.setattr(NotificationOutboxProcessor, "recheck_senders", fail)
        report = await one_pass({})
        assert (report.claimed, report.failures) == (1, 1)  # counted, and the email still went out

    # The school removes its DNS record. The daily check notices, and nothing more is queued or sent.
    dns.records.clear()
    await school.sql("UPDATE school_ses_identities SET readiness_checked_at = NULL WHERE school_id = $1", school.code)
    await one_pass({})
    status = await school.sql("SELECT verification_status FROM school_sender_identities WHERE school_id = $1", school.code)
    assert status[0][0] == "PENDING"
    assert await school.sql("SELECT 1 FROM audit_logs WHERE action = 'SENDER_STATUS_CHANGED' AND school_id = $1", school.code)
    assert await announce("Too late") == 409


@needs_database
async def test_used_migration_cannot_be_undone_and_preflight_reads_it(schools, rem_pg_env):  # noqa: F811
    code, output = await _migrate(rem_pg_env, "--revert", "024_school_communications")
    assert code != 0 and "holds school data" in output
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-B", "-m", "app.cli.migration_preflight",
        env={**os.environ, "DATABASE_URL": rem_pg_env["run_pg_url"], "MIGRATION_DATABASE_URL": rem_pg_env["mig_pg_url"]},
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    report = (await process.communicate())[0].decode()
    assert "pending: none" in report and "base tables are missing" not in report


async def test_event_queue_keeps_what_it_cannot_apply():
    class Queue:
        def __init__(self, bodies):
            self.waiting, self.deleted = [{"Body": b, "ReceiptHandle": b} for b in bodies], []

        def receive_message(self, **_):
            batch, self.waiting = self.waiting[:10], self.waiting[10:]
            return {"Messages": batch}

        def delete_message(self, QueueUrl, ReceiptHandle):
            self.deleted.append(ReceiptHandle)

    class Intake:
        async def handle(self, body):
            if body == b"forged":
                raise SnsVerificationError("INVALID_SIGNATURE")
            if body == b"broken":
                raise ValueError("database down")
            return "APPLIED"

    queue = Queue(["forged", "broken", *(f"event-{n}" for n in range(10))])
    counts = await ses_dispatch.drain_events(Intake(), queue, "url")
    assert counts == {"UNVERIFIED": 1, "FAILED": 1, "APPLIED": 10}
    assert len(queue.deleted) == 10 and not {"forged", "broken"} & set(queue.deleted)


SES_ENV = {
    "SES_ENABLED": "1", "SES_REGION": "ap-south-1", "SES_EXPECTED_ACCOUNT_ID": "123456789012",
    "SES_CONFIGURATION_SET": "erp-events", "SES_LIVE_SENDING": "1", "SES_EVENTS_QUEUE_URL": "", "SES_EVENTS_TOPIC_ARN": "",
}


async def test_live_production_worker_refuses_to_start_without_school_logins(monkeypatch):
    for name, value in {**SES_ENV, "DATABASE_PRINCIPAL_ROUTING": "0"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(config, "IS_PRODUCTION", True)
    with pytest.raises(SystemExit, match="DATABASE_PRINCIPAL_ROUTING"):
        await ses_dispatch.main_async(once=True)


async def test_go_live_check_reports_a_denied_account(monkeypatch, capsys):
    for name, value in {**SES_ENV, "SES_DISPATCH_SCHOOLS": f'{{"{uuid.uuid4()}": "wk-x"}}'}.items():
        monkeypatch.setenv(name, value)

    async def sandbox(*_, **__):
        return SesReadiness(True, False, True, 200, 1, 0)

    async def no_school(tenant, school, problems):
        problems.append(f"School {school}: no verified sender address")

    monkeypatch.setattr(email_go_live_check, "build_admin_clients", lambda _: (None, None))
    monkeypatch.setattr(email_go_live_check, "check_readiness", sandbox)
    monkeypatch.setattr(email_go_live_check, "_school", no_school)
    problems = " | ".join(await email_go_live_check.check())
    for expected in ("has not granted SES production access", "DATABASE_PRINCIPAL_ROUTING", "SES_EVENTS_TOPIC_ARN", "wk-x"):
        assert expected in problems
    assert "123456789012" not in problems + capsys.readouterr().out
