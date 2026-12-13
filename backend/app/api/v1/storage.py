"""
Tenant-Isolated Storage API Router (Gate MT-9).

All uploads enforce `tenants/{tenant_id}/{academic_year_id}/{category}/{uuid}_{filename}`
and every presign/download request verifies `current_user.tenant_id` (HTTP 403 on mismatch).
"""
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status

from app.core.dependencies import require_roles
from app.core.storage import (
    build_tenant_storage_key,
    create_presigned_download_url,
    delete_object,
    get_object_bytes,
    get_tenant_storage_usage,
    put_object_bytes,
    validate_uploaded_file_extension,
    verify_presigned_signature,
    verify_storage_key_tenant_access,
)

router = APIRouter(prefix="/storage", tags=["Tenant-Isolated Object Storage"])

ALL_SCHOOL_ROLES = ["admin", "principal", "teacher", "student", "parent"]
ADMIN_RESTRICTED_CATEGORIES = {"csv_imports", "imports", "backups", "credentials", "payroll", "audit"}


def _extract_category(storage_key: str) -> Optional[str]:
    parts = PurePosixPath((storage_key or "").strip().lstrip("/")).parts
    if len(parts) >= 4 and parts[0] == "tenants":
        return parts[3]
    return None


def _enforce_category_rbac(category: Optional[str], user_role: Optional[str]) -> None:
    if category and category.lower() in ADMIN_RESTRICTED_CATEGORIES:
        if (user_role or "").lower() not in ["admin", "super_admin", "principal"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: Access to storage category '{category}' is restricted to administrators.",
            )


def _actor_tenant_scope(ctx: Dict[str, Any]) -> tuple[str, Optional[str]]:
    tenant_id = ctx.get("tenant_id")
    school_id = ctx.get("school_id")
    primary = str(tenant_id or school_id or "").strip()
    if not primary:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Active tenant context is required for storage access.",
        )
    return primary, (str(school_id) if school_id else None)


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_tenant_file(
    file: UploadFile = File(...),
    category: str = Form("attachments"),
    academic_year_id: Optional[str] = Form("global"),
    ctx: Dict[str, Any] = Depends(require_roles(ALL_SCHOOL_ROLES)),
):
    tenant_scope, _ = _actor_tenant_scope(ctx)
    user_role = ctx.get("role")
    _enforce_category_rbac(category, user_role)
    validate_uploaded_file_extension(file.filename)
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Uploaded file exceeds 10 MB limit.",
        )

    storage_key = build_tenant_storage_key(
        tenant_id=tenant_scope,
        academic_year_id=academic_year_id,
        category=category,
        filename=file.filename or "upload.bin",
    )
    put_object_bytes(storage_key, content)
    presigned_url, exp_ts = create_presigned_download_url(storage_key, tenant_scope)

    return {
        "storage_key": storage_key,
        "tenant_id": tenant_scope,
        "category": category,
        "academic_year_id": academic_year_id or "global",
        "size_bytes": len(content),
        "presigned_url": presigned_url,
        "expires_at": datetime.fromtimestamp(exp_ts, tz=timezone.utc).isoformat(),
    }


@router.get("/presign")
async def get_presigned_download_url(
    key: str = Query(..., min_length=1),
    ctx: Dict[str, Any] = Depends(require_roles(ALL_SCHOOL_ROLES)),
):
    tenant_scope, school_id = _actor_tenant_scope(ctx)
    clean_key = verify_storage_key_tenant_access(
        key,
        tenant_scope,
        actor_school_id=school_id,
    )
    user_role = ctx.get("role")
    category = _extract_category(clean_key)
    _enforce_category_rbac(category, user_role)

    presigned_url, exp_ts = create_presigned_download_url(clean_key, tenant_scope)
    return {
        "storage_key": clean_key,
        "presigned_url": presigned_url,
        "expires_at": datetime.fromtimestamp(exp_ts, tz=timezone.utc).isoformat(),
    }


@router.get("/download")
async def download_tenant_file(
    key: str = Query(..., min_length=1),
    exp: Optional[int] = Query(None),
    sig: Optional[str] = Query(None),
    ctx: Dict[str, Any] = Depends(require_roles(ALL_SCHOOL_ROLES)),
):
    tenant_scope, school_id = _actor_tenant_scope(ctx)
    clean_key = verify_storage_key_tenant_access(
        key,
        tenant_scope,
        actor_school_id=school_id,
    )
    user_role = ctx.get("role")
    category = _extract_category(clean_key)
    _enforce_category_rbac(category, user_role)

    if sig is None or exp is None:
        if (user_role or "").lower() not in ["admin", "super_admin", "principal"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Presigned signature and expiration timestamp are required for download.",
            )
    else:
        verify_presigned_signature(
            clean_key,
            tenant_scope,
            exp_ts=exp,
            sig=sig,
            actor_school_id=school_id,
        )

    data = get_object_bytes(clean_key)
    filename = clean_key.rsplit("/", 1)[-1]
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.delete("/delete", status_code=status.HTTP_200_OK)
async def delete_tenant_file(
    key: str = Query(..., min_length=1),
    ctx: Dict[str, Any] = Depends(require_roles(["admin", "principal", "teacher"])),
):
    tenant_scope, school_id = _actor_tenant_scope(ctx)
    clean_key = verify_storage_key_tenant_access(
        key,
        tenant_scope,
        actor_school_id=school_id,
    )
    _enforce_category_rbac(_extract_category(clean_key), ctx.get("role"))
    deleted = delete_object(clean_key, actor_tenant_id=tenant_scope)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found or already deleted.",
        )
    return {"message": "File deleted successfully", "storage_key": clean_key}


@router.get("/quota", status_code=status.HTTP_200_OK)
async def get_storage_quota_status(
    ctx: Dict[str, Any] = Depends(require_roles(ALL_SCHOOL_ROLES)),
):
    import os
    tenant_scope, _ = _actor_tenant_scope(ctx)
    usage = get_tenant_storage_usage(tenant_scope)
    quota = int(os.getenv("TENANT_STORAGE_QUOTA_BYTES", str(1 * 1024 * 1024 * 1024)))
    return {
        "tenant_id": tenant_scope,
        "used_bytes": usage,
        "quota_bytes": quota,
        "used_mb": round(usage / (1024 * 1024), 2),
        "quota_mb": round(quota / (1024 * 1024), 2),
        "percentage_used": round((usage / quota) * 100, 2) if quota > 0 else 0,
    }

