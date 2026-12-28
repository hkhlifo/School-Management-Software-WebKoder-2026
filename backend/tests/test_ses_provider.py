"""03A SES adapter tests: SDK stubs and a controlled local HTTP endpoint. No AWS access."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
import threading
import time

import boto3
from botocore.config import Config
from botocore.exceptions import (
    ConnectionClosedError,
    EndpointConnectionError,
    NoCredentialsError,
    ParamValidationError,
    ReadTimeoutError,
)
from botocore.stub import Stubber
import pytest

from app.services.email_delivery_provider import EmailSubmission, SubmissionStatus
from app.services.ses_provider import (
    SesEmailDeliveryProvider,
    SesSettings,
    SesUnavailableError,
    build_send_client,
    check_readiness,
    classify_send_error,
    load_ses_settings,
)

SETTINGS = SesSettings(region="ap-south-1", expected_account_id="123456789012", configuration_set="erp-events")
VALID_ENV = {
    "SES_ENABLED": "1",
    "SES_REGION": "ap-south-1",
    "SES_EXPECTED_ACCOUNT_ID": "123456789012",
    "SES_CONFIGURATION_SET": "erp-events",
}


@pytest.fixture(autouse=True)
def isolated_aws_env(monkeypatch, tmp_path):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    for name in ("AWS_PROFILE", "HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)


def _message(**overrides) -> EmailSubmission:
    values = {
        "school_id": "sch-a",
        "notification_id": "ntf-1",
        "attempt_id": "ndl-attempt-1",
        "sender": "School A <office@school-a.example>",
        "destination": "guardian@example.net",
        "subject": "Verify your email address",
        "body_text": "Confirm your email address using this link:\nhttps://erp.example/verify#t",
        "provider_tenant": "wk-school-a",
    }
    values.update(overrides)
    return EmailSubmission(**values)


def _stubbed(settings: SesSettings = SETTINGS):
    client = boto3.client("sesv2", region_name=settings.region)
    return SesEmailDeliveryProvider(settings, client=client), Stubber(client)


# ---------------------------------------------------------------- settings

def test_settings_disabled_by_default():
    assert load_ses_settings({}) is None
    assert load_ses_settings({"SES_ENABLED": "0", "SES_REGION": "ap-south-1"}) is None


def test_settings_valid():
    settings = load_ses_settings(VALID_ENV)
    assert settings == SesSettings("ap-south-1", "123456789012", "erp-events", 5, 10, 4)


@pytest.mark.parametrize(
    "override",
    [
        {"SES_REGION": ""},
        {"SES_REGION": "mumbai"},
        {"SES_EXPECTED_ACCOUNT_ID": "12345"},
        {"SES_CONFIGURATION_SET": "bad name!"},
        {"SES_READ_TIMEOUT_SECONDS": "60"},
        {"SES_CONNECT_TIMEOUT_SECONDS": "10", "SES_READ_TIMEOUT_SECONDS": "10"},
        {"SES_MAX_CONCURRENCY": "0"},
        {"SES_MAX_CONCURRENCY": "four"},
    ],
)
def test_settings_enabled_but_invalid_fails_closed(override):
    with pytest.raises(ValueError):
        load_ses_settings({**VALID_ENV, **override})


# ---------------------------------------------------------------- payload

@pytest.mark.asyncio
async def test_exact_payload_and_acceptance():
    provider, stubber = _stubbed()
    expected = {
        "FromEmailAddress": "School A <office@school-a.example>",
        "Destination": {"ToAddresses": ["guardian@example.net"]},
        "Content": {
            "Simple": {
                "Subject": {"Data": "Verify your email address", "Charset": "UTF-8"},
                "Body": {
                    "Text": {
                        "Data": "Confirm your email address using this link:\nhttps://erp.example/verify#t",
                        "Charset": "UTF-8",
                    }
                },
            }
        },
        "ConfigurationSetName": "erp-events",
        "TenantName": "wk-school-a",
        "EmailTags": [{"Name": "attempt_ref", "Value": "ndl-attempt-1"}],
    }
    stubber.add_response("send_email", {"MessageId": "0109-ses-message"}, expected)
    with stubber:
        result = await provider.submit(_message())
    stubber.assert_no_pending_responses()
    assert result.status == SubmissionStatus.ACCEPTED
    assert result.message_id == "0109-ses-message"


@pytest.mark.asyncio
async def test_reply_to_and_html_are_included_only_when_given():
    provider, stubber = _stubbed()
    message = _message(reply_to="office@school-a.example", body_html="<p>Confirm &amp; continue</p>")
    request = provider.build_request(message)
    assert request["ReplyToAddresses"] == ["office@school-a.example"]
    assert request["Content"]["Simple"]["Body"]["Html"]["Data"] == "<p>Confirm &amp; continue</p>"
    assert "ReplyToAddresses" not in provider.build_request(_message())
    stubber.add_response("send_email", {"MessageId": "m-2"}, request)
    with stubber:
        assert (await provider.submit(message)).status == SubmissionStatus.ACCEPTED


@pytest.mark.asyncio
async def test_tags_carry_only_the_opaque_attempt_reference():
    provider, _ = _stubbed()
    tags = provider.build_request(_message())["EmailTags"]
    assert tags == [{"Name": "attempt_ref", "Value": "ndl-attempt-1"}]
    assert "guardian@example.net" not in json.dumps(tags)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "overrides",
    [
        {"provider_tenant": None},
        {"provider_tenant": "bad tenant"},
        {"attempt_id": "has space"},
        {"destination": "a@example.net,b@example.net"},
        {"destination": ""},
    ],
)
async def test_invalid_submission_is_rejected_without_a_request(overrides):
    provider, stubber = _stubbed()
    with stubber:  # any SDK call would fail: no stubbed responses
        result = await provider.submit(_message(**overrides))
    assert result.status == SubmissionStatus.PERMANENT_FAILURE


@pytest.mark.asyncio
async def test_missing_message_id_is_unknown():
    provider, stubber = _stubbed()
    stubber.add_response("send_email", {})
    with stubber:
        assert (await provider.submit(_message())).status == SubmissionStatus.UNKNOWN


# ---------------------------------------------------------------- error mapping

@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "http_status", "expected"),
    [
        ("TooManyRequestsException", 429, SubmissionStatus.RATE_LIMITED),
        ("LimitExceededException", 400, SubmissionStatus.RATE_LIMITED),
        ("MessageRejected", 400, SubmissionStatus.PERMANENT_FAILURE),
        ("MailFromDomainNotVerifiedException", 400, SubmissionStatus.TEMPORARY_FAILURE),
        ("AccountSuspendedException", 400, SubmissionStatus.TEMPORARY_FAILURE),
        ("SendingPausedException", 400, SubmissionStatus.TEMPORARY_FAILURE),
        ("NotFoundException", 404, SubmissionStatus.TEMPORARY_FAILURE),
        ("BadRequestException", 400, SubmissionStatus.PERMANENT_FAILURE),
        ("AccessDeniedException", 403, SubmissionStatus.TEMPORARY_FAILURE),
        ("ExpiredTokenException", 400, SubmissionStatus.TEMPORARY_FAILURE),
        ("InternalFailure", 500, SubmissionStatus.UNKNOWN),
        ("ServiceUnavailable", 503, SubmissionStatus.UNKNOWN),
    ],
)
async def test_client_error_mapping(code, http_status, expected):
    provider, stubber = _stubbed()
    stubber.add_client_error("send_email", service_error_code=code, http_status_code=http_status)
    with stubber:
        result = await provider.submit(_message())
    assert result.status == expected
    assert result.message_id is None
    # Throttling and account-level interruptions stop the pass; message-level failures do not.
    assert result.halt_pass is (
        expected == SubmissionStatus.RATE_LIMITED
        or code in {"MailFromDomainNotVerifiedException", "AccountSuspendedException",
                    "SendingPausedException", "NotFoundException", "AccessDeniedException"}
    )


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (EndpointConnectionError(endpoint_url="https://email.ap-south-1.amazonaws.com"), SubmissionStatus.TEMPORARY_FAILURE),
        (NoCredentialsError(), SubmissionStatus.TEMPORARY_FAILURE),
        (ParamValidationError(report="bad"), SubmissionStatus.PERMANENT_FAILURE),
        (ReadTimeoutError(endpoint_url="https://email.ap-south-1.amazonaws.com"), SubmissionStatus.UNKNOWN),
        (ConnectionClosedError(endpoint_url="https://email.ap-south-1.amazonaws.com"), SubmissionStatus.UNKNOWN),
        (RuntimeError("unexpected"), SubmissionStatus.UNKNOWN),
    ],
)
def test_transport_error_mapping(exc, expected):
    assert classify_send_error(exc) == expected


# ---------------------------------------------------------------- wire behaviour

class _Endpoint:
    """Local HTTP endpoint that records each SendEmail request and misbehaves on demand."""

    def __init__(self, mode: str):
        self.mode = mode
        self.requests = 0
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                endpoint.requests += 1
                if endpoint.mode == "accept":
                    body = json.dumps({"MessageId": "wire-message-1"}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif endpoint.mode == "error500":
                    body = b'{"message":"internal"}'
                    self.send_response(500)
                    self.send_header("x-amzn-ErrorType", "InternalFailure")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif endpoint.mode == "hang":
                    time.sleep(2.5)
                elif endpoint.mode == "drop":
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


WIRE_SETTINGS = SesSettings(
    region="ap-south-1",
    expected_account_id="123456789012",
    configuration_set="erp-events",
    connect_timeout=1,
    read_timeout=1,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("accept", SubmissionStatus.ACCEPTED),
        ("error500", SubmissionStatus.UNKNOWN),
        ("hang", SubmissionStatus.UNKNOWN),
        ("drop", SubmissionStatus.UNKNOWN),
    ],
)
async def test_single_wire_attempt(mode, expected):
    endpoint = _Endpoint(mode)
    try:
        client = build_send_client(WIRE_SETTINGS, endpoint_url=endpoint.url)
        result = await SesEmailDeliveryProvider(WIRE_SETTINGS, client=client).submit(_message())
    finally:
        endpoint.close()
    assert result.status == expected
    assert endpoint.requests == 1  # never retried, even after a lost response
    if expected == SubmissionStatus.ACCEPTED:
        assert result.message_id == "wire-message-1"


def test_send_client_disables_sdk_retries():
    client = build_send_client(SETTINGS)
    assert client.meta.config.retries["total_max_attempts"] == 1
    assert client.meta.config.connect_timeout == 5
    assert client.meta.config.read_timeout == 10
    assert client.meta.region_name == "ap-south-1"


# ---------------------------------------------------------------- concurrency

@pytest.mark.asyncio
async def test_concurrency_is_bounded():
    import asyncio

    state = {"active": 0, "peak": 0}
    lock = threading.Lock()

    class SlowClient:
        def send_email(self, **_):
            with lock:
                state["active"] += 1
                state["peak"] = max(state["peak"], state["active"])
            time.sleep(0.05)
            with lock:
                state["active"] -= 1
            return {"MessageId": "m"}

    settings = SesSettings("ap-south-1", "123456789012", "erp-events", max_concurrency=2)
    provider = SesEmailDeliveryProvider(settings, client=SlowClient())
    results = await asyncio.gather(*(provider.submit(_message()) for _ in range(6)))
    assert all(r.status == SubmissionStatus.ACCEPTED for r in results)
    assert state["peak"] <= 2


# ---------------------------------------------------------------- readiness

def _readiness_clients():
    ses = boto3.client("sesv2", region_name="ap-south-1", config=Config(retries={"total_max_attempts": 1}))
    sts = boto3.client("sts", region_name="ap-south-1")
    return ses, Stubber(ses), sts, Stubber(sts)


@pytest.mark.asyncio
@pytest.mark.parametrize(("account", "matches"), [("123456789012", True), ("999999999999", False)])
async def test_readiness_reports_account_and_quota(account, matches):
    ses, ses_stub, sts, sts_stub = _readiness_clients()
    sts_stub.add_response("get_caller_identity", {"Account": account, "Arn": f"arn:aws:sts::{account}:assumed-role/ses-send/w", "UserId": "AROATEST"})
    ses_stub.add_response(
        "get_account",
        {
            "ProductionAccessEnabled": False,
            "SendingEnabled": True,
            "SendQuota": {"Max24HourSend": 200.0, "MaxSendRate": 1.0, "SentLast24Hours": 3.0},
        },
    )
    with ses_stub, sts_stub:
        readiness = await check_readiness(SETTINGS, ses_client=ses, sts_client=sts)
    assert readiness.account_matches is matches
    assert readiness.ready is matches
    assert readiness.production_access is False
    assert (readiness.max_24_hour_send, readiness.max_send_rate, readiness.sent_last_24_hours) == (200.0, 1.0, 3.0)


@pytest.mark.asyncio
async def test_readiness_failure_is_sanitized():
    ses, ses_stub, sts, sts_stub = _readiness_clients()
    sts_stub.add_client_error("get_caller_identity", service_error_code="AccessDenied", http_status_code=403)
    with ses_stub, sts_stub, pytest.raises(SesUnavailableError) as info:
        await check_readiness(SETTINGS, ses_client=ses, sts_client=sts)
    assert str(info.value) == "SES readiness check failed"
    assert info.value.__cause__ is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("production", "sending", "allow_sandbox", "sent", "expected"),
    [
        (True, True, False, 3.0, 197),
        (False, True, False, 0.0, 0),
        (False, True, True, 0.0, 200),
        (True, False, True, 0.0, 0),
        (True, True, False, 200.0, 0),
    ],
)
async def test_dispatch_budget_needs_production_access_sending_and_quota(production, sending, allow_sandbox, sent, expected):
    from app.workers.ses_dispatch import dispatch_budget

    ses, ses_stub, sts, sts_stub = _readiness_clients()
    sts_stub.add_response("get_caller_identity", {"Account": "123456789012", "Arn": "arn:aws:iam::123456789012:user/app", "UserId": "AIDATEST"})
    ses_stub.add_response("get_account", {
        "ProductionAccessEnabled": production, "SendingEnabled": sending,
        "SendQuota": {"Max24HourSend": 200.0, "MaxSendRate": 1.0, "SentLast24Hours": sent},
    })
    with ses_stub, sts_stub:
        budget = await dispatch_budget(SETTINGS, ses_client=ses, sts_client=sts, allow_sandbox=allow_sandbox)
    assert budget == expected


@pytest.mark.asyncio
async def test_dispatch_skips_when_readiness_is_unknown():
    from app.workers.ses_dispatch import dispatch_budget

    ses, ses_stub, sts, sts_stub = _readiness_clients()
    sts_stub.add_client_error("get_caller_identity", service_error_code="AccessDenied", http_status_code=403)
    with ses_stub, sts_stub:
        assert await dispatch_budget(SETTINGS, ses_client=ses, sts_client=sts, allow_sandbox=True) == 0
