"""Authenticate Amazon SNS envelopes before any SES event is trusted (Component 03D).

Only signature version 2 (RSA SHA-256) from the one configured topic is accepted. The
signing certificate is fetched over verified HTTPS from the regional SNS host only,
without redirects, and must be a current certificate issued to SNS.
"""

import base64
import binascii
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import re
import threading
from typing import Callable
from urllib.parse import urlsplit

import httpx
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID

MAX_ENVELOPE_BYTES = 300_000
MAX_CERT_BYTES = 16_384
MAX_MESSAGE_AGE = timedelta(hours=6)
_TOPIC = re.compile(r"arn:aws:sns:([a-z]{2}(?:-[a-z]+)+-[0-9]):([0-9]{12}):([A-Za-z0-9_-]{1,256})")
_CERT_PATH = re.compile(r"/SimpleNotificationService-[A-Za-z0-9]{1,64}\.pem")
_SIGNED_FIELDS = {
    "Notification": ("Message", "MessageId", "Subject", "Timestamp", "TopicArn", "Type"),
    "SubscriptionConfirmation": ("Message", "MessageId", "SubscribeURL", "Timestamp", "Token", "TopicArn", "Type"),
    "UnsubscribeConfirmation": ("Message", "MessageId", "SubscribeURL", "Timestamp", "Token", "TopicArn", "Type"),
}


class SnsVerificationError(Exception):
    """The envelope is not an authentic message from the configured topic."""


@dataclass(frozen=True)
class SnsEnvelope:
    type: str
    message_id: str
    topic_arn: str
    message: str
    timestamp: datetime
    token: str | None = None


def topic_region(topic_arn: str) -> str:
    match = _TOPIC.fullmatch(topic_arn or "")
    if match is None:
        raise ValueError("SES_EVENTS_TOPIC_ARN must be an SNS topic ARN")
    return match.group(1)


def fetch_certificate(url: str) -> bytes:
    with httpx.Client(follow_redirects=False, timeout=5.0, verify=True) as client:
        with client.stream("GET", url) as response:
            if response.status_code != 200:
                raise SnsVerificationError("Signing certificate unavailable")
            body = b""
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > MAX_CERT_BYTES:
                    raise SnsVerificationError("Signing certificate too large")
    return body


class SnsVerifier:
    def __init__(self, topic_arn: str, *, fetch: Callable[[str], bytes] = fetch_certificate,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.topic_arn = topic_arn
        self.region = topic_region(topic_arn)
        self._host = f"sns.{self.region}.amazonaws.com"
        self._fetch = fetch
        self._now = now
        self._keys: OrderedDict[str, tuple[rsa.RSAPublicKey, datetime, datetime]] = OrderedDict()
        self._lock = threading.Lock()

    def _certificate_key(self, url: str) -> rsa.RSAPublicKey:
        parts = urlsplit(url)
        if (
            parts.scheme != "https" or parts.hostname != self._host or parts.port is not None
            or parts.username or parts.password or parts.query or parts.fragment
            or not _CERT_PATH.fullmatch(parts.path)
        ):
            raise SnsVerificationError("Untrusted signing certificate URL")
        with self._lock:
            cached = self._keys.get(url)
        if cached is None:
            try:
                certificate = x509.load_pem_x509_certificate(self._fetch(url))
            except SnsVerificationError:
                raise
            except Exception:
                raise SnsVerificationError("Invalid signing certificate") from None
            names = {a.value for a in certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)}
            key = certificate.public_key()
            if not names & {"sns.amazonaws.com", self._host} or not isinstance(key, rsa.RSAPublicKey):
                raise SnsVerificationError("Signing certificate is not issued to SNS")
            cached = (key, certificate.not_valid_before_utc, certificate.not_valid_after_utc)
            with self._lock:
                self._keys[url] = cached
                while len(self._keys) > 8:
                    self._keys.popitem(last=False)
        key, not_before, not_after = cached
        if not not_before <= self._now() <= not_after:
            raise SnsVerificationError("Signing certificate is not current")
        return key

    def verify(self, body: bytes) -> SnsEnvelope:
        if len(body) > MAX_ENVELOPE_BYTES:
            raise SnsVerificationError("Envelope too large")
        try:
            data = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise SnsVerificationError("Malformed envelope") from None
        if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
            raise SnsVerificationError("Malformed envelope")
        kind = data.get("Type")
        fields = _SIGNED_FIELDS.get(kind)
        if fields is None:
            raise SnsVerificationError("Unsupported message type")
        if data.get("TopicArn") != self.topic_arn:
            raise SnsVerificationError("Unexpected topic")
        if data.get("SignatureVersion") != "2":
            raise SnsVerificationError("Signature version 2 is required")
        required = [f for f in fields if f != "Subject"]
        if any(not data.get(f) for f in required) or not data.get("Signature"):
            raise SnsVerificationError("Malformed envelope")
        try:
            timestamp = datetime.fromisoformat(data["Timestamp"].replace("Z", "+00:00"))
            signature = base64.b64decode(data["Signature"], validate=True)
        except (ValueError, binascii.Error):
            raise SnsVerificationError("Malformed envelope") from None
        if timestamp.tzinfo is None or abs(self._now() - timestamp) > MAX_MESSAGE_AGE:
            raise SnsVerificationError("Stale message")
        canonical = "".join(f"{f}\n{data[f]}\n" for f in fields if f in data).encode()
        key = self._certificate_key(data.get("SigningCertURL", ""))
        try:
            key.verify(signature, canonical, padding.PKCS1v15(), hashes.SHA256())
        except InvalidSignature:
            raise SnsVerificationError("Invalid signature") from None
        return SnsEnvelope(
            type=kind, message_id=data["MessageId"], topic_arn=data["TopicArn"],
            message=data["Message"], timestamp=timestamp, token=data.get("Token"),
        )
