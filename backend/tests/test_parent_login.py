"""Parent logins from end to end: the school creates one, the parent signs in, and access can be removed."""

import asyncpg
import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import session as db
from app.main import app
from app.services import student_rate_limit
from app.services.credential import CredentialService
from test_verification_reminders_and_eligibility import (  # noqa: F401  (rem_pg_env is a module fixture)
    _add_student_and_guardian,
    _seed_school_bundle,
    rem_pg_env,
)

pytestmark = pytest.mark.asyncio(loop_scope="module")

ADMIN_PASSWORD = "Admin-Password-1!"


async def call(method, path, token=None, **kwargs):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver", headers=headers) as client:
        return await client.request(method, f"/api/v1{path}", **kwargs)


async def sign_in(school, login_id, password):
    return await call(
        "POST",
        "/auth/login",
        json={"identifier": login_id, "password": password, "school_code": school["school_code"]},
    )


async def wards(token):
    response = await call("GET", "/parent/context", token)
    assert response.status_code == 200, response.text
    return {ward["student_id"] for ward in response.json()["wards"]}


@pytest_asyncio.fixture(loop_scope="module")
async def make_school(rem_pg_env, monkeypatch):  # noqa: F811
    """Schools in a real database, reached through the app with the same session settings as production."""

    def no_redis():
        raise ConnectionError("sign-in limits use their in-memory fallback")

    monkeypatch.setattr(student_rate_limit, "get_redis_client", no_redis)
    engine = rem_pg_env["session_factory"].kw["bind"]
    monkeypatch.setattr(
        db,
        "AsyncSessionLocal",
        async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False),
    )

    async def make(code):
        school = await _seed_school_bundle(rem_pg_env["mig_pg_url"], school_code=code, school_name=code)
        conn = await asyncpg.connect(rem_pg_env["mig_pg_url"])
        try:
            async with conn.transaction():
                await conn.execute("SELECT set_config('app.bypass_rls', 'true', true)")
                school["admin_email"] = await conn.fetchval(
                    "UPDATE users SET password_hash = $1 WHERE school_id = $2 AND user_type = 'admin' RETURNING email",
                    CredentialService.hash_password(ADMIN_PASSWORD),
                    code,
                )
        finally:
            await conn.close()
        response = await sign_in(school, school["admin_email"], ADMIN_PASSWORD)
        assert response.status_code == 200, response.text
        school["admin"] = response.json()["access_token"]
        return school

    async def add_student(school, number, guardian_email=None):
        student = await _add_student_and_guardian(
            rem_pg_env["mig_pg_url"], school, adm_no=number, guardian_email=guardian_email
        )
        details = await call("GET", f"/students/{student['student_id']}", school["admin"])
        assert details.status_code == 200, details.text
        [guardian] = details.json()["data"]["guardians"]
        assert (guardian["login_id"], guardian["login_pending"]) == (None, False)
        return student["student_id"], guardian["id"]

    make.add_student = add_student
    return make


async def test_parent_login_from_creation_to_removal(make_school):
    school = await make_school("sch-parent-flow")
    admin = school["admin"]
    first, first_guardian = await make_school.add_student(school, "PL-1", "asha@example.org")
    second, second_guardian = await make_school.add_student(school, "PL-2")

    # The school creates the login and the parent signs in with it.
    created = await call(
        "POST",
        f"/students/{first}/parent-logins",
        admin,
        json={"guardian_relationship_id": first_guardian, "login_id": " Asha@Example.org "},
    )
    assert created.status_code == 201, created.text
    login = created.json()["data"]
    assert (login["login_id"], login["school_code"]) == ("asha@example.org", school["school_code"])

    signed_in = await sign_in(school, login["login_id"], login["temporary_password"])
    assert signed_in.status_code == 200, signed_in.text
    user, token = signed_in.json()["user"], signed_in.json()["access_token"]
    assert (user["role"], user["redirect_path"], user["must_change_password"]) == ("parent", "/parent", True)
    assert await wards(token) == {first}

    [guardian] = (await call("GET", f"/students/{first}", admin)).json()["data"]["guardians"]
    assert (guardian["login_id"], guardian["login_pending"]) == ("asha@example.org", True)

    # A second child is added to the same login, without touching its password.
    linked = await call(
        "POST",
        f"/students/{second}/parent-logins",
        admin,
        json={"guardian_relationship_id": second_guardian, "login_id": "asha@example.org"},
    )
    assert (linked.status_code, linked.json()["data"]["temporary_password"]) == (201, None)
    assert await wards(token) == {first, second}
    family_fees = await call("GET", "/parent/fees/ledger", token, params={"include_all_wards": "true"})
    assert family_fees.status_code == 200, family_fees.text
    assert {ward["student_id"] for ward in family_fees.json()["wards"]} == {first, second}

    # The parent chooses a password, which ends the first session. The school can reset it later.
    changed = await call(
        "POST",
        "/parent/auth/change-password",
        token,
        json={"current_password": login["temporary_password"], "new_password": "My-Own-Password-1"},
    )
    assert changed.status_code == 200, changed.text
    assert (await call("GET", "/parent/context", token)).status_code == 401
    assert (await sign_in(school, "asha@example.org", "My-Own-Password-1")).status_code == 200
    reset = await call("POST", f"/students/{first}/parent-logins/{first_guardian}/reset-password", admin)
    assert reset.status_code == 200, reset.text
    assert (await sign_in(school, "asha@example.org", "My-Own-Password-1")).status_code == 401
    signed_in = await sign_in(school, "asha@example.org", reset.json()["data"]["temporary_password"])
    token = signed_in.json()["access_token"]

    # Removing one child leaves the other. Removing the last one closes the account.
    removed = await call("DELETE", f"/students/{first}/parent-logins/{first_guardian}", admin)
    assert (removed.status_code, removed.json()["data"]) == (200, {"account_closed": False})
    assert await wards(token) == {second}
    assert (await call("GET", "/parent/context", token, params={"student_id": first})).status_code == 403
    removed = await call("DELETE", f"/students/{second}/parent-logins/{second_guardian}", admin)
    assert (removed.status_code, removed.json()["data"]) == (200, {"account_closed": True})
    assert (await call("GET", "/parent/context", token)).status_code in (401, 403)

    # Creating it again reopens the account with a new password.
    again = await call(
        "POST",
        f"/students/{first}/parent-logins",
        admin,
        json={"guardian_relationship_id": first_guardian, "login_id": "asha@example.org"},
    )
    assert again.status_code == 201, again.text
    signed_in = await sign_in(school, "asha@example.org", again.json()["data"]["temporary_password"])
    assert await wards(signed_in.json()["access_token"]) == {first}


async def test_new_parent_can_sign_in_with_a_phone_number(make_school):
    school = await make_school("sch-parent-phone")
    student, _ = await make_school.add_student(school, "PH-1")
    created = await call(
        "POST",
        f"/students/{student}/parent-logins",
        school["admin"],
        json={"full_name": "Ravi Rao", "relationship_type": "FATHER", "login_id": "+91 98765-43210"},
    )
    assert created.status_code == 201, created.text
    login = created.json()["data"]
    assert (login["name"], login["login_id"]) == ("Ravi Rao", "9876543210")
    signed_in = await sign_in(school, "9876543210", login["temporary_password"])
    assert await wards(signed_in.json()["access_token"]) == {student}


async def test_unsafe_requests_are_refused(make_school):
    school = await make_school("sch-parent-refuse")
    other = await make_school("sch-parent-other")
    student, guardian = await make_school.add_student(school, "RF-1")
    path = f"/students/{student}/parent-logins"

    async def create(token, **body):
        return (await call("POST", path, token, json=body)).status_code

    # Bad login IDs, and an ID that belongs to a staff account.
    assert await create(school["admin"], guardian_relationship_id=guardian, login_id="not a login") == 422
    assert await create(school["admin"], guardian_relationship_id=guardian, login_id=school["admin_email"]) == 409
    assert await create(school["admin"], login_id="new@example.org") == 422  # no name for a new parent

    # Another school cannot reach this student.
    assert await create(other["admin"], guardian_relationship_id=guardian, login_id="x@example.org") == 404
    assert await create(other["admin"], full_name="Intruder", login_id="x@example.org") == 404

    # One login per parent, and one login ID per parent of a student. A parent cannot create logins.
    created = await call(
        "POST", path, school["admin"], json={"guardian_relationship_id": guardian, "login_id": "one@example.org"}
    )
    assert created.status_code == 201, created.text
    assert await create(school["admin"], guardian_relationship_id=guardian, login_id="two@example.org") == 409
    assert await create(school["admin"], full_name="Second Parent", login_id="one@example.org") == 409
    parent = await sign_in(school, "one@example.org", created.json()["data"]["temporary_password"])
    assert await create(parent.json()["access_token"], full_name="Friend", login_id="f@example.org") == 403

    # The refused requests left nothing behind.
    details = await call("GET", f"/students/{student}", school["admin"])
    assert [g["login_id"] for g in details.json()["data"]["guardians"]] == ["one@example.org"]
