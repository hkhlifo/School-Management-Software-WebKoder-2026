"""School sender registration and SES tenant/identity provisioning (Component 03B).

Each school gets one SES tenant. A sending domain is claimed by exactly one school, and
DNS ownership is proved with a per-school TXT token, because an identity that SES already
verified in the shared account proves nothing about which school controls the domain.
Nothing here sends mail or deletes cloud resources.
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import re
import secrets
from typing import Any, Protocol

from botocore.exceptions import ClientError
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config
from app.models.notifications import (
    SchoolSenderIdentity,
    SchoolSesBinding,
    SchoolSesIdentity,
    SenderVerificationStatus as Status,
)
from app.services.notification_recipient_resolver import validate_email_address
from app.services.school_branding import get_school_profile
from app.services.ses_provider import SesSettings, SesUnavailableError

EMAIL = "EMAIL"
OWNERSHIP_RECORD_PREFIX = "_webkoder-ses"
OWNERSHIP_VALUE_PREFIX = "webkoder-ses-verification="
READY_TENANT_STATUSES = {"ENABLED", "REINSTATED"}
_DOMAIN = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
_UNSAFE_DISPLAY = re.compile(r'[<>"\\\x00-\x1f\x7f]')
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_LOCAL_PART = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,38}[a-z0-9])?")
PUBLIC_MAILBOX_DOMAINS = frozenset({
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.in", "ymail.com",
    "rocketmail.com", "outlook.com", "outlook.in", "hotmail.com", "hotmail.co.in", "live.com",
    "msn.com", "icloud.com", "me.com", "mac.com", "aol.com", "rediffmail.com", "proton.me",
    "protonmail.com", "pm.me", "zoho.com", "zohomail.com", "zohomail.in", "gmx.com",
    "mail.com", "yandex.com",
})


class SenderError(Exception):
    status_code = 400

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class SenderNotFound(SenderError):
    status_code = 404


class SenderConflict(SenderError):
    status_code = 409


class SenderInvalid(SenderError):
    status_code = 422


class DnsTxtResolver(Protocol):
    async def txt(self, name: str) -> list[str] | None:
        """TXT values for a name, or None when DNS cannot be checked."""


class OfflineDnsResolver:
    """Default resolver: performs no network lookups, so ownership stays unproven."""

    async def txt(self, name: str) -> list[str] | None:
        return None


class PublicDnsResolver:
    """Live TXT lookup. A missing name is an empty answer; resolver failures stay unknown."""

    def __init__(self, timeout: float = 5.0):
        self.timeout = timeout

    async def txt(self, name: str) -> list[str] | None:
        import dns.asyncresolver
        import dns.exception
        import dns.resolver

        try:
            answer = await dns.asyncresolver.resolve(name, "TXT", lifetime=self.timeout)
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
            return []
        except dns.exception.DNSException:
            return None
        return [b"".join(record.strings).decode("ascii", "replace") for record in answer]


@dataclass(frozen=True)
class TenantState:
    arn: str
    sending_status: str | None


@dataclass(frozen=True)
class IdentityState:
    verified_for_sending: bool
    verification_status: str | None
    dkim_status: str | None
    dkim_tokens: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DnsRecord:
    type: str
    name: str
    value: str


@dataclass(frozen=True)
class SenderView:
    id: str
    display_name: str
    from_email: str
    reply_to_email: str | None
    status: str
    is_default: bool
    is_active: bool
    domain: str | None
    ses_verified: bool
    dkim_status: str | None
    ownership_verified: bool
    tenant_sending_status: str | None
    associated: bool
    readiness_checked_at: datetime | None
    dns_records: list[DnsRecord]
    managed: bool = False  # on a WebKoder subdomain, so WebKoder publishes the DNS records


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def tenant_name_for(settings: SesSettings, school_id: str) -> str:
    digest = hashlib.sha256(f"{settings.expected_account_id}:{settings.region}:{school_id}".encode())
    return f"wk-{digest.hexdigest()[:40]}"


class SesProvisioner:
    """Idempotent SES tenant, identity and association operations by stable name."""

    def __init__(self, settings: SesSettings, client: Any):
        self.settings = settings
        self._client = client
        self._arn_prefix = f"arn:aws:ses:{settings.region}:{settings.expected_account_id}:"

    def identity_arn(self, domain: str) -> str:
        return f"{self._arn_prefix}identity/{domain}"

    def configuration_set_arn(self) -> str:
        return f"{self._arn_prefix}configuration-set/{self.settings.configuration_set}"

    async def _call(self, method: str, tolerate: frozenset[str] = frozenset(), **kwargs: Any) -> dict | None:
        try:
            return await asyncio.to_thread(getattr(self._client, method), **kwargs)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in tolerate:
                return None
            raise SesUnavailableError("SES request failed") from None
        except Exception:  # noqa: BLE001 - sanitized; no provider detail leaves this module
            raise SesUnavailableError("SES request failed") from None

    async def get_tenant(self, name: str) -> TenantState | None:
        response = await self._call("get_tenant", frozenset({"NotFoundException"}), TenantName=name)
        if response is None:
            return None
        tenant = response.get("Tenant", {})
        arn = tenant.get("TenantArn", "")
        if not arn.startswith(self._arn_prefix):
            raise SesUnavailableError("SES account or region mismatch")
        return TenantState(arn=arn, sending_status=tenant.get("SendingStatus"))

    async def ensure_tenant(self, name: str) -> TenantState:
        state = await self.get_tenant(name)
        if state is None:
            await self._call("create_tenant", frozenset({"AlreadyExistsException"}), TenantName=name)
            state = await self.get_tenant(name)
        if state is None:
            raise SesUnavailableError("SES tenant unavailable")
        return state

    async def get_identity(self, domain: str) -> IdentityState | None:
        response = await self._call("get_email_identity", frozenset({"NotFoundException"}), EmailIdentity=domain)
        if response is None:
            return None
        dkim = response.get("DkimAttributes", {})
        return IdentityState(
            verified_for_sending=bool(response.get("VerifiedForSendingStatus")),
            verification_status=response.get("VerificationStatus"),
            dkim_status=dkim.get("Status"),
            dkim_tokens=list(dkim.get("Tokens", [])),
        )

    async def ensure_identity(self, domain: str) -> IdentityState:
        state = await self.get_identity(domain)
        if state is None:
            await self._call("create_email_identity", frozenset({"AlreadyExistsException"}), EmailIdentity=domain)
            state = await self.get_identity(domain)
        if state is None:
            raise SesUnavailableError("SES identity unavailable")
        return state

    async def associated(self, tenant: str, arns: list[str]) -> bool:
        found: set[str] = set()
        token = None
        for _ in range(20):
            kwargs: dict[str, Any] = {"TenantName": tenant, "PageSize": 100}
            if token:
                kwargs["NextToken"] = token
            response = await self._call("list_tenant_resources", frozenset({"NotFoundException"}), **kwargs)
            if response is None:
                return False
            found.update(r.get("ResourceArn") for r in response.get("TenantResources", []))
            token = response.get("NextToken")
            if not token:
                break
        return set(arns) <= found

    async def ensure_associated(self, tenant: str, arns: list[str]) -> bool:
        for arn in arns:
            await self._call(
                "create_tenant_resource_association",
                frozenset({"AlreadyExistsException"}),
                TenantName=tenant,
                ResourceArn=arn,
            )
        return await self.associated(tenant, arns)


def ownership_record(identity: SchoolSesIdentity) -> DnsRecord:
    return DnsRecord(
        "TXT",
        f"{OWNERSHIP_RECORD_PREFIX}.{identity.identity_name}",
        f"{OWNERSHIP_VALUE_PREFIX}{identity.ownership_token}",
    )


def dns_records(identity: SchoolSesIdentity) -> list[DnsRecord]:
    records = [ownership_record(identity)]
    records += [
        DnsRecord("CNAME", f"{token}._domainkey.{identity.identity_name}", f"{token}.dkim.amazonses.com")
        for token in identity.dkim_tokens or []
    ]
    return records


def _domain_of(address: str) -> str:
    return address.rsplit("@", 1)[-1]


def is_managed_domain(domain: str | None) -> bool:
    root = config.SES_MANAGED_DOMAIN
    return bool(root and domain) and (domain == root or domain.endswith(f".{root}"))


class SenderService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        school_id: str,
        user_id: str | None,
        provisioner: SesProvisioner | None,
        resolver: DnsTxtResolver | None = None,
    ):
        if not school_id:
            raise ValueError("Trusted school context is required")
        self.session = session
        self.school_id = school_id
        self.user_id = user_id
        self._provisioner = provisioner
        self.resolver = resolver or OfflineDnsResolver()

    @property
    def provisioner(self) -> SesProvisioner:
        if self._provisioner is None:
            raise SesUnavailableError("SES provisioning is not configured")
        return self._provisioner

    @property
    def settings(self) -> SesSettings:
        return self.provisioner.settings

    # ------------------------------------------------------------------ reads

    async def list(self) -> list[SenderView]:
        senders = (
            await self.session.scalars(
                select(SchoolSenderIdentity)
                .where(SchoolSenderIdentity.school_id == self.school_id, SchoolSenderIdentity.channel == EMAIL)
                .order_by(SchoolSenderIdentity.created_at, SchoolSenderIdentity.id)
            )
        ).all()
        return [await self._view(sender) for sender in senders]

    async def _sender(self, sender_id: str, *, lock: bool = False) -> SchoolSenderIdentity:
        query = select(SchoolSenderIdentity).where(
            SchoolSenderIdentity.school_id == self.school_id,
            SchoolSenderIdentity.id == sender_id,
            SchoolSenderIdentity.channel == EMAIL,
        )
        sender = await self.session.scalar(query.with_for_update() if lock else query)
        if sender is None:
            raise SenderNotFound("Sender not found.")
        return sender

    async def _identity(self, identity_id: str | None, *, lock: bool = False) -> SchoolSesIdentity | None:
        if identity_id is None:
            return None
        query = select(SchoolSesIdentity).where(
            SchoolSesIdentity.school_id == self.school_id, SchoolSesIdentity.id == identity_id
        )
        return await self.session.scalar(query.with_for_update() if lock else query)

    async def _binding(self, binding_id: str, *, lock: bool = False) -> SchoolSesBinding | None:
        query = select(SchoolSesBinding).where(
            SchoolSesBinding.school_id == self.school_id, SchoolSesBinding.id == binding_id
        )
        return await self.session.scalar(query.with_for_update() if lock else query)

    async def _view(self, sender: SchoolSenderIdentity) -> SenderView:
        identity = await self._identity(sender.ses_identity_id)
        binding = await self._binding(identity.binding_id) if identity else None
        return SenderView(
            id=sender.id,
            display_name=sender.display_name,
            from_email=sender.from_email,
            reply_to_email=sender.reply_to_email,
            status=sender.verification_status,
            is_default=sender.is_default,
            is_active=sender.is_active,
            domain=identity.identity_name if identity else sender.domain,
            ses_verified=bool(identity and identity.ses_verification_status == "SUCCESS"),
            dkim_status=identity.dkim_status if identity else None,
            ownership_verified=bool(identity and identity.ownership_verified_at),
            tenant_sending_status=binding.sending_status if binding else None,
            associated=bool(identity and identity.associated_at),
            readiness_checked_at=identity.readiness_checked_at if identity else None,
            dns_records=dns_records(identity) if identity and identity.revoked_at is None else [],
            managed=is_managed_domain(sender.domain),
        )

    # ------------------------------------------------------------------ register

    @staticmethod
    def _validate(
        display_name: str, from_email: str, reply_to: str | None, *, managed: bool = False,
    ) -> tuple[str, str, str | None, str]:
        name = (display_name or "").strip()
        if not 1 <= len(name) <= 150 or _UNSAFE_DISPLAY.search(name):
            raise SenderInvalid("Display name must be 1 to 150 characters without quotes, angle brackets or control characters.")
        address = (from_email or "").strip().lower()
        domain = _domain_of(address)
        if address.count("@") != 1 or not _DOMAIN.fullmatch(domain):
            raise SenderInvalid("From address must use a valid domain.")
        if domain in PUBLIC_MAILBOX_DOMAINS:
            raise SenderInvalid(
                "Public mailbox domains cannot send school email. Use a domain the school controls."
            )
        if is_managed_domain(domain) and not managed:
            raise SenderInvalid("This domain belongs to WebKoder. Use the WebKoder address option instead.")
        reply = (reply_to or "").strip().lower() or None
        if reply is not None:
            reply_domain = _domain_of(reply)
            if reply.count("@") != 1 or not (reply_domain == domain or reply_domain.endswith("." + domain)):
                raise SenderInvalid("Reply-To must use the same domain as the From address.")
        return name, address, reply, domain

    async def register(self, display_name: str, from_email: str, reply_to: str | None = None) -> SenderView:
        return await self._claim(*self._validate(display_name, from_email, reply_to))

    async def managed_option(self) -> tuple[str | None, str | None]:
        """The school's own WebKoder subdomain and its Reply-To. The domain is None when not offered.

        Replies go only to the contact address on the school's profile, never to a typed one.
        """
        if not config.SES_MANAGED_DOMAIN:
            return None, None
        profile = await get_school_profile(self.session, self.school_id)
        label = str(profile["slug"] or "").lower()
        reply, _ = validate_email_address(profile["contact_email"])
        return f"{label}.{config.SES_MANAGED_DOMAIN}" if _DNS_LABEL.fullmatch(label) else None, reply

    async def register_managed(self, display_name: str, local_part: str) -> SenderView:
        """Register an address on that subdomain. The same DNS ownership and DKIM checks apply."""
        domain, reply = await self.managed_option()
        if domain is None:
            raise SenderConflict("WebKoder addresses are not available for this school.")
        local = (local_part or "").strip().lower()
        if not _LOCAL_PART.fullmatch(local) or ".." in local:
            raise SenderInvalid("Before the @ sign use 1 to 40 letters, numbers, dots or hyphens.")
        name, address, _, domain = self._validate(display_name, f"{local}@{domain}", None, managed=True)
        return await self._claim(name, address, reply, domain)

    async def _claim(self, name: str, address: str, reply: str | None, domain: str) -> SenderView:
        self.provisioner  # fail before any claim when provisioning is not configured

        await self.session.execute(text("SELECT pg_advisory_xact_lock(hashtext('school_ses_identity_claims'))"))
        if await self.session.scalar(text("SELECT ses_identity_claim_conflicts(:domain)"), {"domain": domain}):
            raise SenderConflict("This domain or a related domain is registered by another school.")

        existing = await self.session.scalar(
            select(SchoolSenderIdentity)
            .where(
                SchoolSenderIdentity.school_id == self.school_id,
                SchoolSenderIdentity.channel == EMAIL,
                SchoolSenderIdentity.from_email == address,
            )
            .with_for_update()
        )
        if existing is not None and existing.verification_status != Status.REVOKED.value:
            raise SenderConflict("This From address is already registered.")

        binding = await self._active_binding()
        identity = await self.session.scalar(
            select(SchoolSesIdentity)
            .where(
                SchoolSesIdentity.school_id == self.school_id,
                SchoolSesIdentity.identity_name == domain,
                SchoolSesIdentity.revoked_at.is_(None),
            )
            .with_for_update()
        )
        if identity is None:
            identity = SchoolSesIdentity(
                school_id=self.school_id,
                binding_id=binding.id,
                identity_name=domain,
                ownership_token=secrets.token_hex(16),
                dkim_tokens=[],
            )
            self.session.add(identity)

        sender = existing or SchoolSenderIdentity(school_id=self.school_id, channel=EMAIL, from_email=address)
        sender.display_name = name
        sender.reply_to_email = reply
        sender.domain = domain
        sender.verification_status = Status.PENDING.value
        sender.verified_at = None
        sender.is_default = False
        sender.is_active = True
        sender.created_by_user_id = sender.created_by_user_id or self.user_id
        if existing is None:
            self.session.add(sender)
        try:
            await self.session.flush()
        except IntegrityError:
            raise SenderConflict("This domain or address is already registered.") from None
        sender.ses_identity_id = identity.id
        sender.provider_identity_ref = self.provisioner.identity_arn(domain)
        await self.session.flush()

        await self._provision_and_evaluate(binding, identity, sender)
        return await self._view(sender)

    async def _active_binding(self) -> SchoolSesBinding:
        binding = await self.session.scalar(
            select(SchoolSesBinding)
            .where(SchoolSesBinding.school_id == self.school_id, SchoolSesBinding.is_active.is_(True))
            .with_for_update()
        )
        if binding is None:
            binding = SchoolSesBinding(
                school_id=self.school_id,
                aws_account_id=self.settings.expected_account_id,
                region=self.settings.region,
                tenant_name=tenant_name_for(self.settings, self.school_id),
                configuration_set_name=self.settings.configuration_set,
                is_active=True,
            )
            self.session.add(binding)
            await self.session.flush()
        elif (binding.aws_account_id, binding.region) != (self.settings.expected_account_id, self.settings.region):
            raise SenderConflict("The school is bound to a different email provider account.")
        return binding

    async def _provision_and_evaluate(
        self, binding: SchoolSesBinding, identity: SchoolSesIdentity, sender: SchoolSenderIdentity
    ) -> None:
        tenant = await self.provisioner.ensure_tenant(binding.tenant_name)
        state = await self.provisioner.ensure_identity(identity.identity_name)
        arns = [self.provisioner.identity_arn(identity.identity_name), self.provisioner.configuration_set_arn()]
        associated = await self.provisioner.ensure_associated(binding.tenant_name, arns)
        await self._apply(binding, identity, sender, tenant, state, associated)

    # ------------------------------------------------------------------ sync

    async def sync(self, sender_id: str) -> SenderView:
        self.provisioner  # fail before locking when provisioning is not configured
        sender = await self._sender(sender_id, lock=True)
        if sender.verification_status == Status.REVOKED.value:
            raise SenderConflict("This sender has been revoked.")
        identity = await self._identity(sender.ses_identity_id, lock=True)
        if identity is None or identity.revoked_at is not None:
            raise SenderConflict("This sender is not managed by the email provider.")
        binding = await self._binding(identity.binding_id, lock=True)
        tenant = await self.provisioner.get_tenant(binding.tenant_name)
        state = await self.provisioner.get_identity(identity.identity_name)
        arns = [self.provisioner.identity_arn(identity.identity_name), self.provisioner.configuration_set_arn()]
        associated = tenant is not None and await self.provisioner.associated(binding.tenant_name, arns)
        await self._apply(binding, identity, sender, tenant, state, associated)
        return await self._view(sender)

    async def _apply(
        self,
        binding: SchoolSesBinding,
        identity: SchoolSesIdentity,
        sender: SchoolSenderIdentity,
        tenant: TenantState | None,
        state: IdentityState | None,
        associated: bool,
    ) -> None:
        now = _utcnow()
        binding.tenant_arn = tenant.arn if tenant else None
        binding.sending_status = tenant.sending_status if tenant else None
        binding.readiness_checked_at = now
        identity.identity_arn = self.provisioner.identity_arn(identity.identity_name) if state else None
        identity.ses_verification_status = state.verification_status if state else None
        identity.dkim_status = state.dkim_status if state else None
        identity.dkim_tokens = state.dkim_tokens if state else []
        identity.associated_at = (identity.associated_at or now) if associated else None
        identity.readiness_checked_at = now

        record = ownership_record(identity)
        values = await self.resolver.txt(record.name)
        if values is not None:
            identity.ownership_verified_at = (
                (identity.ownership_verified_at or now) if record.value in values else None
            )

        ready = bool(
            state
            and state.verified_for_sending
            and state.dkim_status == "SUCCESS"
            and identity.ownership_verified_at
            and associated
            and tenant
            and tenant.sending_status in READY_TENANT_STATUSES
        )
        failed = state is None or "FAILED" in {state.verification_status, state.dkim_status}
        if ready:
            sender.verified_at = sender.verified_at or now
            sender.verification_status = Status.VERIFIED.value
        else:
            sender.verification_status = Status.FAILED.value if failed else Status.PENDING.value
            sender.verified_at = None
            sender.is_default = False
        await self.session.flush()

    # ------------------------------------------------------------------ default / revoke

    async def set_default(self, sender_id: str) -> SenderView:
        senders = (
            await self.session.scalars(
                select(SchoolSenderIdentity)
                .where(SchoolSenderIdentity.school_id == self.school_id, SchoolSenderIdentity.channel == EMAIL)
                .order_by(SchoolSenderIdentity.id)
                .with_for_update()
            )
        ).all()
        target = next((s for s in senders if s.id == sender_id), None)
        if target is None:
            raise SenderNotFound("Sender not found.")
        if target.verification_status != Status.VERIFIED.value or not target.is_active:
            raise SenderConflict("Only an active verified sender can be the default.")
        for sender in senders:
            if sender.is_default and sender.id != target.id:
                sender.is_default = False
        await self.session.flush()
        target.is_default = True
        await self.session.flush()
        return await self._view(target)

    async def revoke(self, sender_id: str, reason: str = "ADMIN_REVOKED") -> SenderView:
        sender = await self._sender(sender_id, lock=True)
        sender.verification_status = Status.REVOKED.value
        sender.is_active = False
        sender.is_default = False
        sender.verified_at = None
        identity = await self._identity(sender.ses_identity_id, lock=True)
        if identity is not None and identity.revoked_at is None:
            remaining = await self.session.scalar(
                select(func.count())
                .select_from(SchoolSenderIdentity)
                .where(
                    SchoolSenderIdentity.school_id == self.school_id,
                    SchoolSenderIdentity.ses_identity_id == identity.id,
                    SchoolSenderIdentity.id != sender.id,
                    SchoolSenderIdentity.verification_status != Status.REVOKED.value,
                )
            )
            if not remaining:
                identity.revoked_at = _utcnow()
                identity.revoked_by_user_id = self.user_id
                identity.revocation_reason = reason
        await self.session.flush()
        return await self._view(sender)
