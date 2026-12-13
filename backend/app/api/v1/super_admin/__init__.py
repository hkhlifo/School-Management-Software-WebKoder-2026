from fastapi import APIRouter

from app.api.v1.super_admin.audit import router as audit_router
from app.api.v1.super_admin.auth import router as auth_router
from app.api.v1.super_admin.plans import router as plans_router
from app.api.v1.super_admin.telemetry import router as telemetry_router
from app.api.v1.super_admin.tenants import router as tenants_router

router = APIRouter(prefix="/super-admin")
router.include_router(auth_router)
router.include_router(telemetry_router)
router.include_router(plans_router)
router.include_router(tenants_router)
router.include_router(audit_router)
