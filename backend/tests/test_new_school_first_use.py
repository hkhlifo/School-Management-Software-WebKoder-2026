"""First use of a newly onboarded school: the default timetable schedule and student details."""

import pytest

from app.api.v1.principal.timetable import _resolve_section_bell_schedule
from app.db.session import apply_pg_tenant_gucs
from app.services.student_lifecycle import StudentLifecycleService
from test_verification_reminders_and_eligibility import (  # noqa: F401  (rem_pg_env is a module fixture)
    _add_student_and_guardian,
    _seed_school_bundle,
    rem_pg_env,
)

pytestmark = pytest.mark.asyncio(loop_scope="module")


async def test_first_timetable_view_creates_the_default_schedule_once(rem_pg_env):
    school = await _seed_school_bundle(
        rem_pg_env["mig_pg_url"], school_code="sch-first-timetable", school_name="First Timetable"
    )
    views = []
    for _ in range(2):
        async with rem_pg_env["session_factory"]() as session:
            await apply_pg_tenant_gucs(session, school["tenant_uuid"], school["school_code"], bypass_rls=False)
            template, slots = await _resolve_section_bell_schedule(
                session, school["school_code"], school["ay_id"], school["cls_id"]
            )
            views.append((template.id, [(slot.order_index, slot.name) for slot in slots]))

    assert views[0] == views[1]
    assert len(views[0][1]) == 11
    assert views[0][1][0] == (1, "Assembly")


async def test_student_details_include_the_guardian(rem_pg_env):
    school = await _seed_school_bundle(
        rem_pg_env["mig_pg_url"], school_code="sch-student-details", school_name="Student Details"
    )
    student = await _add_student_and_guardian(
        rem_pg_env["mig_pg_url"], school, adm_no="DET-1", guardian_email="det1@example.org"
    )
    async with rem_pg_env["session_factory"]() as session:
        await apply_pg_tenant_gucs(session, school["tenant_uuid"], school["school_code"], bypass_rls=False)
        details = await StudentLifecycleService.get_student_details(
            session, school["school_code"], student["student_id"]
        )

    [guardian] = details.guardians
    assert (guardian.display_name, guardian.contact_email) == ("Guardian DET-1", "det1@example.org")
