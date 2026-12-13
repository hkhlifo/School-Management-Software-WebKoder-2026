"""Integration coverage for daily register finalization and in-app absence alerts."""

import asyncio
from datetime import date, datetime, timezone
import json
import os

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import select, update
from sqlalchemy.engine import make_url

from app.api.v1.parent import attendance as parent_attendance
from app.api.v1.parent.deps import require_parent
from app.api.v1.teacher import attendance as teacher_attendance
from app.api.v1.teacher import routes as teacher_routes
from app.api.v1.teacher.deps import require_teacher
from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.db.session import get_db_session
from app.models.notifications import Notification, NotificationOutbox
from app.models.portal_extensions import TeacherProxyAllocation
from app.models.principal import AttendanceSession, ClassTeacherAssignment
from app.models.student_lifecycle import GuardianPermission
from app.models.user import User
from app.services.attendance_absence_notifications import ATTENDANCE_ABSENCE
from app.workers.notification_tasks import run_tick
from app.workers.settings import load_settings
from test_verification_reminders_and_eligibility import (
    _add_student_and_guardian, _bind_gucs, _seed_school_bundle, rem_pg_env,
)


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_ADMIN_URL"), reason="Requires disposable PostgreSQL")
@pytest.mark.asyncio(loop_scope="module")
async def test_finalize_and_deliver_to_authorized_guardian_once(rem_pg_env, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "testing")
    monkeypatch.setenv("DATABASE_PRINCIPAL_ROUTING", "0")
    sessions = rem_pg_env["session_factory"]
    school = "sch-05-attendance"
    bundle = await _seed_school_bundle(
        rem_pg_env["mig_pg_url"], school_code=school, school_name="Synthetic attendance school",
    )
    corrected, eligible, restricted = [
        await _add_student_and_guardian(
            rem_pg_env["mig_pg_url"], bundle, adm_no=f"A-{index}",
            guardian_email=f"fixture-{index}@example.test", with_user_account=True,
            can_receive_notifications=index != 2,
        )
        for index in range(3)
    ]
    teacher_id, section, tenant = bundle["admin_user_id"], bundle["sec_id"], bundle["tenant_uuid"]
    today = date.today().isoformat()
    proxy_id = "usr-fixture-attendance-proxy"
    context = bind_tenant_context(tenant, school)
    try:
        async with sessions.begin() as session:
            await _bind_gucs(session)
            session.add(ClassTeacherAssignment(
                school_id=school, session_id=bundle["ay_id"], section_id=section, teacher_id=teacher_id,
            ))
            session.add(User(
                id=proxy_id, school_id=school, user_type="teacher", name="Synthetic proxy",
                email="attendance-proxy@example.test", password_hash="unused",
            ))
            await session.flush()
            session.add(TeacherProxyAllocation(
                school_id=school, original_teacher_id=teacher_id, substitute_teacher_id=proxy_id,
                section_id=section, period_number=1, proxy_date=date.fromisoformat(today),
            ))

        app = FastAPI()
        app.include_router(teacher_attendance.router, prefix="/teacher")
        app.include_router(teacher_routes.router, prefix="/teacher")
        app.include_router(parent_attendance.router, prefix="/parent")

        async def db():
            async with sessions.begin() as session:
                await _bind_gucs(session)
                yield session

        def teacher(request: Request):
            return {"user_id": request.headers.get("x-fixture-teacher", teacher_id), "school_id": school}

        def parent(request: Request):
            return {"user_id": request.headers["x-fixture-parent"], "school_id": school, "role": "parent"}

        app.dependency_overrides.update({get_db_session: db, require_teacher: teacher, require_parent: parent})
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as api:
            payload = {"section_id": section, "target_date": today}
            entry = {"student_id": corrected["student_id"], "status": "ABSENT"}
            saves = await asyncio.gather(*[
                api.post("/teacher/attendance/submit", json={**payload, "records": [entry]})
                for _ in range(2)
            ])
            assert all(response.status_code == 200 for response in saves)
            sheet = (await api.get("/teacher/attendance/sheet", params=payload)).json()["data"]
            old_revision = sheet["register_updated_at"]
            finalize = {**payload, "register_updated_at": old_revision}
            assert (await api.post("/teacher/attendance/finalize", json=finalize)).status_code == 409

            records = [
                {**entry, "status": "PRESENT"},
                {"student_id": eligible["student_id"], "status": "ABSENT"},
                {"student_id": restricted["student_id"], "status": "ABSENT"},
            ]
            bulk = {"section_id": section, "attendance_date": today, "records": records}
            proxy = {"x-fixture-teacher": proxy_id}
            assert (await api.post("/teacher/attendance/bulk", json=bulk, headers=proxy)).status_code == 200
            assert (await api.post("/teacher/attendance/finalize", json=finalize)).status_code == 409
            sheet = (await api.get("/teacher/attendance/sheet", params=payload)).json()["data"]
            finalize["register_updated_at"] = sheet["register_updated_at"]
            forbidden = await api.post("/teacher/attendance/finalize", json=finalize,
                                       headers={"x-fixture-teacher": "unassigned"})
            assert forbidden.status_code == 403
            assert (await api.post("/teacher/attendance/finalize", json=finalize, headers=proxy)).status_code == 403

            real_enqueue = teacher_attendance.enqueue_absences

            async def fail_after_enqueue(*args):
                await real_enqueue(*args)
                raise HTTPException(503, "Synthetic finalization failure")

            with monkeypatch.context() as scoped_patch:
                scoped_patch.setattr(teacher_attendance, "enqueue_absences", fail_after_enqueue)
                assert (await api.post("/teacher/attendance/finalize", json=finalize)).status_code == 503
            async with sessions.begin() as session:
                await _bind_gucs(session)
                assert (await session.scalar(select(AttendanceSession.status))) == "SUBMITTED"
                assert (await session.scalars(select(NotificationOutbox))).all() == []

            results = await asyncio.gather(*[
                api.post("/teacher/attendance/finalize", json=finalize) for _ in range(2)
            ])
            assert all(response.status_code == 200 for response in results)
            assert results[0].json()["data"] == results[1].json()["data"]
            assert (await api.post("/teacher/attendance/submit", json={**payload, "records": records})).status_code == 409
            assert (await api.post("/teacher/attendance/bulk", json=bulk, headers=proxy)).status_code == 409
            sheet = (await api.get("/teacher/attendance/sheet", params=payload)).json()["data"]
            assert sheet["register_status"] == "FINALIZED"

            async with sessions.begin() as session:
                await _bind_gucs(session)
                events = (await session.scalars(select(NotificationOutbox))).all()
                assert {event.payload_json["student_id"] for event in events} == {
                    eligible["student_id"], restricted["student_id"],
                }
                assert all(event.event_type == ATTENDANCE_ABSENCE for event in events)
                assert (await session.scalars(select(Notification))).all() == []

            worker = load_settings({
                "ENVIRONMENT": "testing",
                "NOTIFICATION_SCHEDULER_ENABLED": "1",
                "NOTIFICATION_SIMULATION_DATABASE": make_url(rem_pg_env["run_pg_url"]).database,
                "DATABASE_URL": rem_pg_env["run_pg_url"],
                "NOTIFICATION_BROKER_URL": "redis://127.0.0.1:6379/9",
                "NOTIFICATION_SIMULATION_SCHOOLS": json.dumps({str(tenant): school}),
            })
            ticks = await asyncio.gather(*[
                run_tick(worker, "outbox", str(tenant), school, f"fixture-{i}") for i in range(2)
            ])
            assert sum(tick["absences_processed"] for tick in ticks) == 2

            async with sessions.begin() as session:
                await _bind_gucs(session)
                alert = (await session.scalars(select(Notification))).one()
                assert alert.recipient_user_id == eligible["user_id"]
                assert alert.student_id == eligible["student_id"]

            async def overview(guardian, student):
                return await api.get("/parent/attendance/overview", params={"student_id": student},
                                     headers={"x-fixture-parent": guardian})

            authorized = await overview(eligible["user_id"], eligible["student_id"])
            assert authorized.status_code == 200
            assert len(authorized.json()["absence_alerts"]) == 1
            other_ward = await overview(eligible["user_id"], restricted["student_id"])
            assert other_ward.status_code == 403
            blocked = await overview(restricted["user_id"], restricted["student_id"])
            assert blocked.status_code == 200 and blocked.json()["absence_alerts"] == []

            async with sessions.begin() as session:
                await _bind_gucs(session)
                await session.execute(update(GuardianPermission).where(
                    GuardianPermission.guardian_relationship_id == eligible["relationship_id"],
                    GuardianPermission.permission_code == "VIEW_ATTENDANCE",
                ).values(revoked_at=datetime.now(timezone.utc)))
            revoked = await overview(eligible["user_id"], eligible["student_id"])
            assert revoked.status_code == 200 and revoked.json()["absence_alerts"] == []
    finally:
        reset_tenant_context(context)
