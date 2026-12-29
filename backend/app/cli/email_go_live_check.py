"""Read-only check that real school email can be switched on.

    python -m app.cli.email_go_live_check

Run it on the worker's server, with the worker's environment. It sends nothing and changes nothing.
It prints yes/no facts, counts and school IDs, never keys, account numbers or addresses. It exits
non-zero while something blocks sending.
"""

import asyncio
from contextlib import asynccontextmanager
import os
import sys

import boto3

from app.core import config
from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.db.principal_sessions import principal_routing_enabled, principal_session
from app.services.bulk_email_verification_service import verified_email_sender
from app.services.school_emails import dispatch_enabled
from app.services.ses_event_service import load_event_settings
from app.services.ses_provider import SesUnavailableError, build_admin_clients, check_readiness, load_ses_settings
from app.workers.ses_dispatch import load_schools


@asynccontextmanager
async def _school_session(tenant, school: str):
    """The same database login the worker uses for this school."""
    context = bind_tenant_context(tenant, school)
    try:
        if principal_routing_enabled():
            async with principal_session("worker", school, tenant) as session:
                yield session
            return
        from app.db.session import AsyncSessionLocal, apply_pg_tenant_gucs

        async with AsyncSessionLocal.begin() as session:
            session.info["tenant_school_id"] = school
            await apply_pg_tenant_gucs(session, tenant, school)
            yield session
    finally:
        reset_tenant_context(context)


async def _account(settings, problems: list[str]) -> None:
    ses, sts = build_admin_clients(settings)
    try:
        state = await check_readiness(settings, ses_client=ses, sts_client=sts)
    except SesUnavailableError:
        problems.append("Amazon SES cannot be read. Check the AWS credentials, region and network")
        return
    print(f"SES production access: {state.production_access}; sending enabled: {state.sending_enabled}")
    print(f"SES quota: {state.max_24_hour_send:.0f} per 24 hours, {state.max_send_rate:.0f} per second, "
          f"{state.sent_last_24_hours:.0f} used")
    if not state.account_matches:
        problems.append("The AWS credentials belong to a different account than SES_EXPECTED_ACCOUNT_ID")
    if not state.production_access:
        problems.append("AWS has not granted SES production access. In the sandbox only verified recipients get email")
    if not state.sending_enabled:
        problems.append("AWS has paused sending for this account")


async def _events(settings, problems: list[str]) -> None:
    queue_url = os.environ.get("SES_EVENTS_QUEUE_URL", "").strip()
    if load_event_settings(os.environ, settings) is None or not queue_url:
        problems.append("SES_EVENTS_TOPIC_ARN and SES_EVENTS_QUEUE_URL are needed for bounces and complaints")
        return
    sqs = boto3.session.Session(region_name=settings.region).client("sqs")
    try:
        state = await asyncio.to_thread(
            sqs.get_queue_attributes, QueueUrl=queue_url,
            AttributeNames=["ApproximateNumberOfMessages", "RedrivePolicy"],
        )
    except Exception as exc:  # noqa: BLE001 - SDK messages name the account
        problems.append(f"The SES event queue cannot be read ({type(exc).__name__})")
        return
    values = state.get("Attributes", {})
    print(f"SES events waiting: {values.get('ApproximateNumberOfMessages', '0')}")
    if "RedrivePolicy" not in values:
        problems.append("The SES event queue has no dead-letter queue")


async def _school(tenant, school: str, problems: list[str]) -> None:
    try:
        async with _school_session(tenant, school) as session:
            enabled = await dispatch_enabled(session, school)
            sender = await verified_email_sender(session, school)
    except Exception as exc:  # noqa: BLE001 - report the class only, never connection details
        problems.append(f"School {school}: its worker database login failed ({type(exc).__name__})")
        return
    print(f"School {school}: email switched on: {enabled}; verified sender: {sender is not None}")
    if not enabled:
        problems.append(f"School {school}: email is switched off in its settings")
    if sender is None:
        problems.append(f"School {school}: no verified sender address")


async def check() -> list[str]:
    problems: list[str] = []
    try:
        settings = load_ses_settings(os.environ)
        schools = load_schools(os.environ.get("SES_DISPATCH_SCHOOLS", ""))
    except ValueError as exc:
        return [str(exc)]
    if settings is None:
        return ["SES_ENABLED is not 1"]
    print(f"Live sending switch: {'on' if os.environ.get('SES_LIVE_SENDING') == '1' else 'off'}")
    if os.environ.get("SES_ALLOW_SANDBOX", "").strip() == "1":
        problems.append("SES_ALLOW_SANDBOX must be 0 in production")
    if not os.environ.get("EMAIL_VERIFICATION_BASE_URL", "").startswith("https://"):
        problems.append("EMAIL_VERIFICATION_BASE_URL must be the https address of the portal")
    if not config.IS_PRODUCTION:
        problems.append("ENVIRONMENT is not production")
    if not principal_routing_enabled():
        problems.append("DATABASE_PRINCIPAL_ROUTING must be 1 for live sending in production")
    await _account(settings, problems)
    try:
        await _events(settings, problems)
    except ValueError as exc:
        problems.append(str(exc))
    for tenant, school in schools.items():
        await _school(tenant, school, problems)
    return problems


def main() -> None:
    problems = asyncio.run(check())
    for problem in problems:
        print(f"BLOCKER: {problem}")
    print("Ready for go-live" if not problems else f"Not ready: {len(problems)} blocker(s)")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
