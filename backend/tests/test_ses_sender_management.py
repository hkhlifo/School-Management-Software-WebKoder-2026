"""03B sender and SES tenant management on disposable PostgreSQL with RLS. No AWS access."""

import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import asyncpg
import boto3
from botocore.exceptions import ClientError
from botocore.stub import Stubber
from httpx import ASGITransport, AsyncClient
import jwt
import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.api.v1.admin import email_senders as api
from app.core import dependencies
from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.db.session import apply_pg_tenant_gucs, get_db_session
from app.main import app
from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY
from app.models.notifications import SchoolSenderIdentity, SchoolSesBinding, SchoolSesIdentity
from app.services.ses_provider import SesSettings, SesUnavailableError
from app.services.ses_sender_service import (
    OWNERSHIP_RECORD_PREFIX,
    OWNERSHIP_VALUE_PREFIX,
    SenderConflict,
    SenderInvalid,
    SenderNotFound,
    SenderService,
    SesProvisioner,
    tenant_name_for,
)
from test_verification_reminders_and_eligibility import rem_pg_env  # noqa: F401  (module fixture)

pytestmark = pytest.mark.asyncio(loop_scope="module")

SETTINGS = SesSettings(region="ap-south-1", expected_account_id="123456789012", configuration_set="erp-events")
SCHOOL_A, SCHOOL_B = "sch-ses-a", "sch-ses-b"
ADMIN_A, ADMIN_B, TEACHER_A = "usr-ses-a-admin", "usr-ses-b-admin", "usr-ses-a-teacher"


class FakeSesAdmin:
    """Stateful stand-in for the SES v2 admin client, with failure injection."""

    def __init__(self, account: str = "123456789012"):
        self.account = account
        self.tenants: dict[str, str] = {}
        self.identities: dict[str, dict] = {}
        self.associations: dict[str, set[str]] = defaultdict(set)
        self.fail_on: set[str] = set()
        self.calls: list[str] = []

    def _enter(self, method: str) -> None:
        self.calls.append(method)
        if method in self.fail_on:
            raise ClientError(
                {"Error": {"Code": "ServiceUnavailable"}, "ResponseMetadata": {"HTTPStatusCode": 503}}, method
            )

    @staticmethod
    def _missing(op: str) -> ClientError:
        return ClientError({"Error": {"Code": "NotFoundException"}, "ResponseMetadata": {"HTTPStatusCode": 404}}, op)

    def get_tenant(self, TenantName):
        self._enter("get_tenant")
        if TenantName not in self.tenants:
            raise self._missing("GetTenant")
        arn = f"arn:aws:ses:ap-south-1:{self.account}:tenant/{TenantName}/t-1"
        return {"Tenant": {"TenantName": TenantName, "TenantArn": arn, "SendingStatus": self.tenants[TenantName]}}

    def create_tenant(self, TenantName):
        self._enter("create_tenant")
        self.tenants.setdefault(TenantName, "ENABLED")
        return {}

    def get_email_identity(self, EmailIdentity):
        self._enter("get_email_identity")
        if EmailIdentity not in self.identities:
            raise self._missing("GetEmailIdentity")
        i = self.identities[EmailIdentity]
        return {
            "IdentityType": "DOMAIN",
            "VerifiedForSendingStatus": i["verified"],
            "VerificationStatus": i["status"],
            "DkimAttributes": {"Status": i["dkim"], "Tokens": i["tokens"]},
        }

    def create_email_identity(self, EmailIdentity):
        self._enter("create_email_identity")
        self.identities.setdefault(
            EmailIdentity,
            {"verified": False, "status": "PENDING", "dkim": "PENDING", "tokens": ["tok1", "tok2", "tok3"]},
        )
        return {}

    def create_tenant_resource_association(self, TenantName, ResourceArn):
        self._enter("create_tenant_resource_association")
        self.associations[TenantName].add(ResourceArn)
        return {}

    def list_tenant_resources(self, TenantName, PageSize, NextToken=None):
        self._enter("list_tenant_resources")
        return {"TenantResources": [{"ResourceArn": arn} for arn in sorted(self.associations[TenantName])]}

    def verify(self, domain: str) -> None:
        self.identities[domain].update(verified=True, status="SUCCESS", dkim="SUCCESS")


class FakeDns:
    def __init__(self):
        self.records: dict[str, list[str]] = {}

    async def txt(self, name: str):
        return self.records.get(name, [])

    def publish(self, view) -> None:
        txt = next(r for r in view.dns_records if r.type == "TXT")
        self.records[txt.name] = [txt.value]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def env(rem_pg_env):  # noqa: F811
    conn = await asyncpg.connect(rem_pg_env["mig_pg_url"])
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.bypass_rls', 'true', true)")
            await conn.execute(
                """
                INSERT INTO schools (id, name, code, state, district, is_active, created_at, updated_at) VALUES
                    ('sch-ses-a', 'SES School A', 'SESA', 'KA', 'BLR', TRUE, NOW(), NOW()),
                    ('sch-ses-b', 'SES School B', 'SESB', 'KA', 'BLR', TRUE, NOW(), NOW());
                INSERT INTO users (
                    id, school_id, user_type, name, email, password_hash,
                    is_active, must_change_password, account_status, credential_version, created_at, updated_at
                ) VALUES
                    ('usr-ses-a-admin', 'sch-ses-a', 'admin', 'A Admin', 'admin@ses-a.test', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                    ('usr-ses-a-teacher', 'sch-ses-a', 'teacher', 'A Teacher', 't@ses-a.test', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                    ('usr-ses-b-admin', 'sch-ses-b', 'admin', 'B Admin', 'admin@ses-b.test', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW());
                """
            )
            await conn.execute(
                f'GRANT EXECUTE ON FUNCTION ses_identity_claim_conflicts(text) TO "{rem_pg_env["run_role"]}"'
            )
    finally:
        await conn.close()
    return rem_pg_env


@asynccontextmanager
async def school(env, school_id, *, fake=None, dns=None, user_id=None, provisioner="default"):
    context = bind_tenant_context(None, school_id)
    try:
        async with env["session_factory"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, None, school_id)
                if provisioner == "default":
                    provisioner = SesProvisioner(SETTINGS, fake or FakeSesAdmin())
                yield SenderService(
                    session, school_id=school_id, user_id=user_id, provisioner=provisioner, resolver=dns
                ), session
    finally:
        reset_tenant_context(context)


# ---------------------------------------------------------------- registration and claims

async def test_register_creates_binding_identity_and_dns_instructions(env):
    fake, dns = FakeSesAdmin(), FakeDns()
    async with school(env, SCHOOL_A, fake=fake, dns=dns, user_id=ADMIN_A) as (service, _):
        view = await service.register("Green Valley School", "Office@GreenValley.example", "admissions@greenvalley.example")
    assert view.status == "PENDING" and view.is_active and not view.is_default
    assert view.from_email == "office@greenvalley.example"
    assert view.domain == "greenvalley.example"
    assert view.associated and view.tenant_sending_status == "ENABLED"
    types = sorted(r.type for r in view.dns_records)
    assert types == ["CNAME", "CNAME", "CNAME", "TXT"]
    txt = next(r for r in view.dns_records if r.type == "TXT")
    assert txt.name == f"{OWNERSHIP_RECORD_PREFIX}.greenvalley.example"
    assert txt.value.startswith(OWNERSHIP_VALUE_PREFIX)
    tenant = tenant_name_for(SETTINGS, SCHOOL_A)
    assert fake.associations[tenant] == {
        "arn:aws:ses:ap-south-1:123456789012:identity/greenvalley.example",
        "arn:aws:ses:ap-south-1:123456789012:configuration-set/erp-events",
    }
    async with school(env, SCHOOL_A) as (_, session):
        binding = await session.scalar(select(SchoolSesBinding))
        assert (binding.tenant_name, binding.aws_account_id, binding.region) == (tenant, "123456789012", "ap-south-1")
        assert binding.tenant_arn.startswith("arn:aws:ses:ap-south-1:123456789012:tenant/")


async def test_exact_and_related_domains_conflict_across_schools(env):
    for address in ("hello@greenvalley.example", "a@mail.greenvalley.example", "a@example"):
        with pytest.raises((SenderConflict, SenderInvalid)):
            async with school(env, SCHOOL_B, user_id=ADMIN_B) as (service, _):
                await service.register("Other School", address)
    with pytest.raises(SenderConflict):
        async with school(env, SCHOOL_B, user_id=ADMIN_B) as (service, _):
            await service.register("Other School", "x@mail.greenvalley.example")
    async with school(env, SCHOOL_B, user_id=ADMIN_B) as (service, _):
        view = await service.register("Hill School", "office@hillschool.example")
    assert view.domain == "hillschool.example"


async def test_parent_domain_of_existing_claim_conflicts(env):
    async with school(env, SCHOOL_B, user_id=ADMIN_B) as (service, _):
        await service.register("Hill Campus", "campus@north.hillcampus.example")
    with pytest.raises(SenderConflict):
        async with school(env, SCHOOL_A, user_id=ADMIN_A) as (service, _):
            await service.register("A", "x@hillcampus.example")


async def test_repeated_registration_and_shared_domain_reuse(env):
    with pytest.raises(SenderConflict):
        async with school(env, SCHOOL_A, user_id=ADMIN_A) as (service, _):
            await service.register("Again", "office@greenvalley.example")
    async with school(env, SCHOOL_A, user_id=ADMIN_A) as (service, _):
        await service.register("Principal", "principal@greenvalley.example")
    async with school(env, SCHOOL_A) as (_, session):
        identities = (await session.scalars(
            select(SchoolSesIdentity).where(SchoolSesIdentity.identity_name == "greenvalley.example")
        )).all()
        bindings = await session.scalar(select(func.count()).select_from(SchoolSesBinding))
    assert len(identities) == 1 and bindings == 1


@pytest.mark.parametrize(
    ("name", "address", "reply"),
    [
        ("School", "office@gmail.com", None),
        ("School", "office@greenvalley.example", "office@other.example"),
        ('Bad "Name"', "office2@greenvalley.example", None),
        ("Line\nBreak", "office2@greenvalley.example", None),
        ("School", "not-an-address", None),
    ],
)
async def test_invalid_registration_is_rejected(env, name, address, reply):
    with pytest.raises(SenderInvalid):
        async with school(env, SCHOOL_A, user_id=ADMIN_A) as (service, _):
            await service.register(name, address, reply)


async def test_rls_hides_other_school_rows(env):
    async with school(env, SCHOOL_B) as (service, session):
        domains = {v.domain for v in await service.list()}
        assert "greenvalley.example" not in domains
        visible = await session.scalars(select(SchoolSesIdentity.school_id))
        assert set(visible.all()) == {SCHOOL_B}
    async with school(env, SCHOOL_A) as (_, session):
        a_sender = await session.scalar(
            select(SchoolSenderIdentity.id).where(SchoolSenderIdentity.from_email == "office@greenvalley.example")
        )
    with pytest.raises(SenderNotFound):
        async with school(env, SCHOOL_B, user_id=ADMIN_B) as (service, _):
            await service.revoke(a_sender)


# ---------------------------------------------------------------- AWS failure and reconciliation

async def test_partial_aws_success_then_rollback_reconciles_on_retry(env):
    fake = FakeSesAdmin()
    fake.fail_on.add("create_tenant_resource_association")
    with pytest.raises(SesUnavailableError):
        async with school(env, SCHOOL_A, fake=fake, user_id=ADMIN_A) as (service, _):
            await service.register("Riverside", "office@riverside.example")
    assert "riverside.example" in fake.identities  # cloud side partly provisioned
    async with school(env, SCHOOL_A) as (_, session):
        assert not await session.scalar(
            select(func.count()).select_from(SchoolSesIdentity).where(SchoolSesIdentity.identity_name == "riverside.example")
        )
    fake.fail_on.clear()
    fake.calls.clear()
    async with school(env, SCHOOL_A, fake=fake, user_id=ADMIN_A) as (service, _):
        view = await service.register("Riverside", "office@riverside.example")
    assert view.associated
    assert "create_email_identity" not in fake.calls  # existing resource reused by stable name


async def test_wrong_account_in_tenant_arn_persists_nothing(env):
    fake = FakeSesAdmin(account="999999999999")
    with pytest.raises(SesUnavailableError):
        async with school(env, SCHOOL_A, fake=fake, user_id=ADMIN_A) as (service, _):
            await service.register("Lakeside", "office@lakeside.example")
    async with school(env, SCHOOL_A) as (_, session):
        assert not await session.scalar(
            select(func.count()).select_from(SchoolSenderIdentity)
            .where(SchoolSenderIdentity.from_email == "office@lakeside.example")
        )


async def test_register_without_provider_fails_before_any_claim(env):
    with pytest.raises(SesUnavailableError):
        async with school(env, SCHOOL_A, user_id=ADMIN_A, provisioner=None) as (service, _):
            await service.register("Nowhere", "office@nowhere.example")


async def test_exact_aws_requests_for_a_fresh_registration(env):
    client = boto3.client("sesv2", region_name="ap-south-1", aws_access_key_id="x", aws_secret_access_key="x")
    stub = Stubber(client)
    tenant = tenant_name_for(SETTINGS, SCHOOL_B)
    domain = "stubbed.example"
    tenant_arn = f"arn:aws:ses:ap-south-1:123456789012:tenant/{tenant}/t-9"
    identity_arn = f"arn:aws:ses:ap-south-1:123456789012:identity/{domain}"
    config_arn = "arn:aws:ses:ap-south-1:123456789012:configuration-set/erp-events"
    tenant_body = {"Tenant": {"TenantName": tenant, "TenantArn": tenant_arn, "SendingStatus": "ENABLED"}}
    identity_body = {
        "IdentityType": "DOMAIN", "VerifiedForSendingStatus": False, "VerificationStatus": "PENDING",
        "DkimAttributes": {"Status": "PENDING", "Tokens": ["k1"]},
    }
    stub.add_response("get_tenant", tenant_body, {"TenantName": tenant})  # binding exists from earlier test
    stub.add_client_error(
        "get_email_identity", service_error_code="NotFoundException", http_status_code=404,
        expected_params={"EmailIdentity": domain},
    )
    stub.add_response("create_email_identity", {"IdentityType": "DOMAIN", "VerifiedForSendingStatus": False}, {"EmailIdentity": domain})
    stub.add_response("get_email_identity", identity_body, {"EmailIdentity": domain})
    for arn in (identity_arn, config_arn):
        stub.add_response("create_tenant_resource_association", {}, {"TenantName": tenant, "ResourceArn": arn})
    stub.add_response(
        "list_tenant_resources",
        {"TenantResources": [{"ResourceType": "EMAIL_IDENTITY", "ResourceArn": identity_arn},
                             {"ResourceType": "CONFIGURATION_SET", "ResourceArn": config_arn}]},
        {"TenantName": tenant, "PageSize": 100},
    )
    with stub:
        async with school(env, SCHOOL_B, user_id=ADMIN_B, provisioner=SesProvisioner(SETTINGS, client)) as (service, _):
            view = await service.register("Stubbed", "office@stubbed.example")
    stub.assert_no_pending_responses()
    assert view.associated and [r.name for r in view.dns_records if r.type == "CNAME"] == [f"k1._domainkey.{domain}"]


# ---------------------------------------------------------------- sync, default and revoke

async def _register(env, fake, dns, address):
    async with school(env, SCHOOL_A, fake=fake, dns=dns, user_id=ADMIN_A) as (service, _):
        return await service.register("Sunrise", address)


async def _sync(env, fake, dns, sender_id):
    async with school(env, SCHOOL_A, fake=fake, dns=dns, user_id=ADMIN_A) as (service, _):
        return await service.sync(sender_id)


async def test_sync_requires_dkim_ownership_and_enabled_tenant(env):
    fake, dns = FakeSesAdmin(), FakeDns()
    view = await _register(env, fake, dns, "office@sunrise.example")
    assert (await _sync(env, fake, dns, view.id)).status == "PENDING"  # DKIM pending
    fake.verify("sunrise.example")
    assert (await _sync(env, fake, dns, view.id)).status == "PENDING"  # TXT ownership missing
    dns.publish(view)
    synced = await _sync(env, fake, dns, view.id)
    assert synced.status == "VERIFIED" and synced.ownership_verified and synced.ses_verified
    fake.tenants[tenant_name_for(SETTINGS, SCHOOL_A)] = "DISABLED"
    assert (await _sync(env, fake, dns, view.id)).status == "PENDING"  # paused tenant
    fake.tenants[tenant_name_for(SETTINGS, SCHOOL_A)] = "ENABLED"
    fake.identities["sunrise.example"]["dkim"] = "FAILED"
    assert (await _sync(env, fake, dns, view.id)).status == "FAILED"
    fake.verify("sunrise.example")
    assert (await _sync(env, fake, dns, view.id)).status == "VERIFIED"


async def test_default_selection_is_exclusive_and_verified_only(env):
    fake, dns = FakeSesAdmin(), FakeDns()
    first = await _register(env, fake, dns, "one@dawn.example")
    second = await _register(env, fake, dns, "two@dawn.example")
    with pytest.raises(SenderConflict):
        async with school(env, SCHOOL_A, user_id=ADMIN_A) as (service, _):
            await service.set_default(first.id)
    fake.verify("dawn.example")
    dns.publish(first)
    await _sync(env, fake, dns, first.id)
    await _sync(env, fake, dns, second.id)

    async def make_default(sender_id):
        async with school(env, SCHOOL_A, user_id=ADMIN_A) as (service, _):
            return await service.set_default(sender_id)

    await asyncio.gather(make_default(first.id), make_default(second.id))
    async with school(env, SCHOOL_A) as (_, session):
        defaults = await session.scalar(
            select(func.count()).select_from(SchoolSenderIdentity).where(SchoolSenderIdentity.is_default.is_(True))
        )
    assert defaults == 1

    fake.tenants[tenant_name_for(SETTINGS, SCHOOL_A)] = "DISABLED"  # readiness lost clears default
    await _sync(env, fake, dns, first.id)
    await _sync(env, fake, dns, second.id)
    async with school(env, SCHOOL_A) as (_, session):
        assert not await session.scalar(
            select(func.count()).select_from(SchoolSenderIdentity).where(SchoolSenderIdentity.is_default.is_(True))
        )
    fake.tenants[tenant_name_for(SETTINGS, SCHOOL_A)] = "ENABLED"


async def test_revoke_disables_sender_and_releases_domain_claim(env):
    fake = FakeSesAdmin()
    view = await _register(env, fake, FakeDns(), "only@sunset.example")
    async with school(env, SCHOOL_A, user_id=ADMIN_A) as (service, _):
        revoked = await service.revoke(view.id)
    assert revoked.status == "REVOKED" and not revoked.is_active and revoked.dns_records == []
    with pytest.raises(SenderConflict):
        await _sync(env, fake, FakeDns(), view.id)
    async with school(env, SCHOOL_B, user_id=ADMIN_B) as (service, _):
        claimed = await service.register("New Owner", "office@sunset.example")
    assert claimed.domain == "sunset.example"
    assert "delete_email_identity" not in fake.calls  # no cloud deletion


# ---------------------------------------------------------------- API

@pytest_asyncio.fixture(loop_scope="module")
async def client(env, monkeypatch):
    fake, dns = FakeSesAdmin(), FakeDns()

    async def session_override():
        async with env["session_factory"]() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db_session, session_override)
    monkeypatch.setitem(app.dependency_overrides, api.get_ses_provisioner, lambda: SesProvisioner(SETTINGS, fake))
    monkeypatch.setitem(app.dependency_overrides, api.get_dns_resolver, lambda: dns)
    monkeypatch.setattr(
        dependencies, "verify_tenant_active",
        AsyncMock(side_effect=lambda _session, **claims: (None, claims["school_id_fallback"])),
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http, fake, dns


def _headers(role, user, school_id):
    token = jwt.encode(
        {
            "sub": user, "user_id": user, "role": role, "school_id": school_id, "credential_version": 1,
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        },
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )
    return {"Authorization": f"Bearer {token}"}


URL = "/api/v1/admin/email-senders"


async def test_api_register_sync_default_and_list(client):
    http, fake, dns = client
    headers = _headers("admin", ADMIN_A, SCHOOL_A)
    created = await http.post(URL, headers=headers, json={"display_name": "Api School", "from_email": "desk@apischool.example"})
    assert created.status_code == 201, created.text
    assert created.headers["cache-control"] == "private, no-store"
    body = created.json()
    assert body["status"] == "PENDING" and {r["type"] for r in body["dns_records"]} == {"TXT", "CNAME"}
    fake.verify("apischool.example")
    txt = next(r for r in body["dns_records"] if r["type"] == "TXT")
    dns.records[txt["name"]] = [txt["value"]]
    synced = await http.post(f"{URL}/{body['id']}/sync", headers=headers)
    assert synced.status_code == 200 and synced.json()["status"] == "VERIFIED"
    default = await http.post(f"{URL}/{body['id']}/default", headers=headers)
    assert default.status_code == 200 and default.json()["is_default"] is True
    listed = await http.get(URL, headers=headers)
    assert listed.status_code == 200 and body["id"] in {s["id"] for s in listed.json()}


async def test_api_access_and_input_contract(client, monkeypatch):
    http, _, _ = client
    a_admin = _headers("admin", ADMIN_A, SCHOOL_A)
    sender_id = (await http.get(URL, headers=a_admin)).json()[0]["id"]

    teacher = await http.post(f"{URL}/{sender_id}/sync", headers=_headers("teacher", TEACHER_A, SCHOOL_A))
    assert teacher.status_code == 403
    other_school = await http.post(f"{URL}/{sender_id}/sync", headers=_headers("admin", ADMIN_B, SCHOOL_B))
    assert other_school.status_code == 404
    smuggled = await http.post(URL, headers=a_admin, json={
        "display_name": "X", "from_email": "x@smuggle.example", "school_id": SCHOOL_B, "tenant_name": "wk-other",
    })
    assert smuggled.status_code == 422
    public = await http.post(URL, headers=a_admin, json={"display_name": "X", "from_email": "x@gmail.com"})
    assert public.status_code == 422
    conflict = await http.post(URL, headers=_headers("admin", ADMIN_B, SCHOOL_B), json={
        "display_name": "B", "from_email": "b@apischool.example",
    })
    assert conflict.status_code == 409

    monkeypatch.setitem(app.dependency_overrides, api.get_ses_provisioner, lambda: None)
    disabled = await http.post(URL, headers=a_admin, json={"display_name": "X", "from_email": "x@off.example"})
    assert disabled.status_code == 503
    still_listed = await http.get(URL, headers=a_admin)
    assert still_listed.status_code == 200
    revoked = await http.post(f"{URL}/{sender_id}/revoke", headers=a_admin)
    assert revoked.status_code == 200 and revoked.json()["status"] == "REVOKED"


async def test_api_provider_outage_is_bounded(client):
    http, fake, _ = client
    fake.fail_on.add("get_tenant")
    response = await http.post(URL, headers=_headers("admin", ADMIN_A, SCHOOL_A), json={
        "display_name": "Outage", "from_email": "x@outage.example",
    })
    assert response.status_code == 503
    assert response.json()["detail"] == "The email provider is temporarily unavailable."
