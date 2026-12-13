"""
Tenant-Namespaced Object Storage Helpers & Cross-Tenant Isolation Guards (Gate MT-9).

Enforces strict tenant prefix structure:
    tenants/{tenant_id}/{academic_year_id}/{category}/{uuid}_{filename}
"""
from __future__ import annotations

import hashlib
import hmac
import os
from pathlib import Path, PurePosixPath
import re
import time
from typing import Optional
from urllib.parse import urlencode
from uuid import UUID, uuid4

from fastapi import HTTPException, status

from app.core.config import STORAGE_PRESIGN_SECRET
from app.middleware.tenant import JWT_SECRET_KEY

_SAFE_SEGMENT_RE = re.compile(r"[^A-Za-z0-9._-]+")

ALLOWED_UPLOAD_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".docx",
    ".xlsx",
    ".pptx",
    ".txt",
    ".csv",
}


def validate_uploaded_file_extension(filename: Optional[str]) -> str:
    if not filename or "." not in filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must have a valid extension.",
        )
    ext = PurePosixPath(filename).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"File extension '{ext}' is not permitted. Permitted types: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}",
        )
    return ext


def get_storage_root() -> Path:
    default_root = Path(__file__).resolve().parents[2] / ".storage"
    root = Path(os.getenv("STORAGE_ROOT", str(default_root))).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def sanitize_filename(filename: str) -> str:
    raw_name = Path(filename or "file").name.strip()
    if not raw_name or raw_name in {".", ".."}:
        raw_name = "file"
    cleaned = _SAFE_SEGMENT_RE.sub("_", raw_name).strip("._")
    return cleaned or "file"


def _sanitize_segment(value: Optional[str], fallback: str) -> str:
    raw = (value or "").strip()
    if not raw or ".." in raw or "/" in raw or "\\" in raw:
        return fallback
    cleaned = _SAFE_SEGMENT_RE.sub("-", raw).strip(".-")
    return cleaned or fallback


def build_tenant_storage_key(
    tenant_id: UUID | str,
    academic_year_id: Optional[str],
    category: str,
    filename: str,
    *,
    file_uuid: Optional[str] = None,
) -> str:
    tid_str = str(tenant_id or "").strip()
    if not tid_str or ".." in tid_str or "/" in tid_str or "\\" in tid_str:
        raise ValueError("Valid tenant_id is required for storage key namespacing.")

    ay_seg = _sanitize_segment(academic_year_id, "global")
    cat_seg = _sanitize_segment(category, "attachments")
    safe_name = sanitize_filename(filename)
    uid = _sanitize_segment(file_uuid, uuid4().hex[:16])

    return f"tenants/{tid_str}/{ay_seg}/{cat_seg}/{uid}_{safe_name}"


def extract_tenant_from_storage_key(storage_key: str) -> str:
    normalized = (storage_key or "").strip().lstrip("/")
    if not normalized or ".." in PurePosixPath(normalized).parts or "\\" in normalized:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Invalid or malformed tenant storage path.",
        )
    parts = PurePosixPath(normalized).parts
    if len(parts) < 5 or parts[0] != "tenants" or not parts[1]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Storage object path lacks strict tenant namespace.",
        )
    return parts[1]


def verify_storage_key_tenant_access(
    storage_key: str,
    actor_tenant_id: Optional[UUID | str],
    *,
    actor_school_id: Optional[str] = None,
) -> str:
    """
    Verify that `storage_key` resides under `tenants/{tenant_id}/...` belonging to the caller.
    Raises HTTP 403 Forbidden on any mismatch or missing tenant prefix.
    """
    key_tenant_id = extract_tenant_from_storage_key(storage_key)
    allowed_ids = {
        str(v).strip().lower()
        for v in (actor_tenant_id, actor_school_id)
        if v is not None and str(v).strip()
    }
    if not allowed_ids or key_tenant_id.strip().lower() not in allowed_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Cross-tenant storage access denied.",
        )
    return (storage_key or "").strip().lstrip("/")


def _sign_payload(storage_key: str, tenant_scope: str, exp_ts: int) -> str:
    msg = f"{storage_key}|{tenant_scope}|{exp_ts}".encode("utf-8")
    return hmac.new(STORAGE_PRESIGN_SECRET.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def create_presigned_download_url(
    storage_key: str,
    actor_tenant_id: UUID | str,
    *,
    expires_in_seconds: int = 900,
) -> tuple[str, int]:
    clean_key = verify_storage_key_tenant_access(storage_key, actor_tenant_id)
    exp_ts = int(time.time()) + max(30, expires_in_seconds)
    sig = _sign_payload(clean_key, str(actor_tenant_id), exp_ts)
    qs = urlencode({"key": clean_key, "exp": exp_ts, "sig": sig})
    return f"/api/v1/storage/download?{qs}", exp_ts


def verify_presigned_signature(
    storage_key: str,
    actor_tenant_id: Optional[UUID | str],
    exp_ts: int,
    sig: str,
    *,
    actor_school_id: Optional[str] = None,
) -> None:
    clean_key = verify_storage_key_tenant_access(
        storage_key, actor_tenant_id, actor_school_id=actor_school_id
    )
    if exp_ts < int(time.time()):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Presigned download URL has expired.",
        )
    candidates = [str(v) for v in (actor_tenant_id, actor_school_id) if v is not None and str(v).strip()]
    for candidate in candidates:
        expected = _sign_payload(clean_key, candidate, exp_ts)
        if hmac.compare_digest(expected, sig or ""):
            return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Forbidden: Invalid presigned URL signature.",
    )


def get_tenant_storage_usage(tenant_id: str) -> int:
    root = get_storage_root()
    tenant_dir = (root / "tenants" / str(tenant_id)).resolve()
    if not tenant_dir.exists() or not tenant_dir.is_relative_to(root):
        return 0
    total_bytes = 0
    for p in tenant_dir.rglob("*"):
        if p.is_file():
            total_bytes += p.stat().st_size
    return total_bytes


def enforce_tenant_storage_quota(tenant_id: str, incoming_bytes: int) -> None:
    current_usage = get_tenant_storage_usage(tenant_id)
    quota = int(os.getenv("TENANT_STORAGE_QUOTA_BYTES", str(1 * 1024 * 1024 * 1024)))  # 1 GB default
    if current_usage + incoming_bytes > quota:
        raise HTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail=f"Storage quota exceeded for this tenant. Current: {current_usage / (1024*1024):.2f} MB, Limit: {quota / (1024*1024):.2f} MB.",
        )


def _resolve_disk_path(storage_key: str) -> Path:
    root = get_storage_root()
    target = (root / storage_key).resolve()
    if not target.is_relative_to(root):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Storage path escapes root directory.",
        )
    return target


def put_object_bytes(storage_key: str, content: bytes) -> Path:
    tenant_id = extract_tenant_from_storage_key(storage_key)
    enforce_tenant_storage_quota(tenant_id, len(content))
    target = _resolve_disk_path(storage_key)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def delete_object(storage_key: str, actor_tenant_id: Optional[str] = None) -> bool:
    if actor_tenant_id:
        clean_key = verify_storage_key_tenant_access(storage_key, actor_tenant_id)
    else:
        clean_key = storage_key
    target = _resolve_disk_path(clean_key)
    if target.is_file():
        target.unlink()
        return True
    return False


def get_object_bytes(storage_key: str) -> bytes:
    target = _resolve_disk_path(storage_key)
    if not target.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Requested file object does not exist.",
        )
    return target.read_bytes()
