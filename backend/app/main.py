from contextlib import asynccontextmanager
import logging
import os
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.turnstile import CaptchaRequiredError
from app.core.access_logging import is_verification_token_path, verification_query_redactor
from app.services.student_rate_limit import RateLimitExceededError

from app.api.v1.academic_context import router as context_router
from app.api.v1.academic_structure import router as structure_router
from app.api.v1.admin.academics import router as academics_router
from app.api.v1.admin.audit import router as audit_router
from app.api.v1.admin.auth import router as auth_router
from app.api.v1.admin.certificates import router as admin_certificates_router
from app.api.v1.admin.communication_settings import router as admin_communication_settings_router
from app.api.v1.admin.communications import router as admin_communications_router
from app.api.v1.admin.email_senders import router as admin_email_senders_router
from app.api.v1.ses_events import router as ses_events_router
from app.api.v1.admin.dashboard import router as dashboard_router
from app.api.v1.admin.principal import router as admin_principal_router
from app.api.v1.admin.school_communications import router as admin_school_communications_router
from app.api.v1.admin.subjects import router as subjects_router
from app.api.v1.principal import router as principal_router
from app.api.v1.students import router as students_router
from app.api.v1.teacher_employments import router as teachers_router
from app.api.v1.fee_heads import router as fee_heads_router
from app.api.v1.fee_structures import router as fee_structures_router
from app.api.v1.fee_ledgers import router as fee_ledgers_router
from app.api.v1.fee_pos import router as fee_pos_router
from app.api.v1.email_verification import router as email_verification_router
from app.api.v1.auth import router as unified_auth_router
from app.api.v1.preferences import router as preferences_router
from app.api.v1.teacher import router as teacher_router
from app.api.v1.student import router as student_router
from app.api.v1.parent import router as parent_router
from app.api.v1.public import router as public_router
from app.api.v1.storage import router as storage_router
from app.api.v1.super_admin import router as super_admin_router
from app.core.cache import clear_all_cache, invalidate_prefix, invalidate_school_cache
from app.core.config import parse_cors_settings, IS_PRODUCTION
from app.core.tenant_context import resolve_active_school_id
from app.db.runtime_security import verify_runtime_database_security
from app.db.session import engine
from app.middleware.tenant import IS_TESTING, TenantContextMiddleware, get_current_school_id

logger = logging.getLogger("app.main")

@asynccontextmanager
async def lifespan(_app: FastAPI):
    logging.getLogger("uvicorn.access").addFilter(verification_query_redactor)
    if not IS_TESTING:
        await verify_runtime_database_security(engine)
    yield


app = FastAPI(
    title="WebKoder School ERP Software Admin API",
    version="2.0.0",
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
    lifespan=lifespan,
)

@app.exception_handler(RateLimitExceededError)
async def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceededError):
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={
            "error": "RATE_LIMITED",
            "retry_after": exc.retry_after,
            "message": exc.message,
        },
        headers={"Retry-After": str(exc.retry_after)},
    )


@app.exception_handler(CaptchaRequiredError)
async def captcha_required_handler(request: Request, exc: CaptchaRequiredError):
    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN,
        content={"error": exc.error_code},
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled server exception: %s", exc)
    msg = (str(exc) or "Internal Server Error") if IS_TESTING else "Internal Server Error"
    return JSONResponse(
        status_code=500,
        content={
            "success": False,
            "detail": msg,
            "error": {"code": "INTERNAL_SERVER_ERROR", "message": msg}
        },
    )

CORS_ORIGINS, CORS_ORIGIN_REGEX = parse_cors_settings()


@app.middleware("http")
async def security_headers_guard(request: Request, call_next):
    try:
        response = await call_next(request)
    except Exception as exc:
        if not is_verification_token_path(request.url.path):
            raise
        logger.error("Verification request failed (%s)", type(exc).__name__)
        response = JSONResponse(status_code=500, content={"detail": "Internal Server Error"})
    if request.url.path.startswith("/api/") and "cache-control" not in response.headers:
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"

    # Auto-invalidate affected cache scopes on successful mutating requests
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and response.status_code < 400:
        path = request.url.path
        if path.startswith("/api/v1/super-admin"):
            await invalidate_prefix("super_admin:")
            await invalidate_prefix("public:")
            if "/tenants" in path:
                await clear_all_cache()
        elif path.startswith("/api/v1/"):
            sid = resolve_active_school_id() or get_current_school_id()
            if sid:
                await invalidate_school_cache(str(sid))
            if "/class-types" in path:
                await invalidate_prefix("global:class_types")
    return response


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    if request.method == "DELETE" and request.url.path.startswith("/api/v1/super-admin/tenants/"):
        return JSONResponse(status_code=422, content={"detail": "Enter the school code and current owner password."})
    if is_verification_token_path(request.url.path):
        return JSONResponse(status_code=422, content={"detail": "Invalid verification request"})
    if request.url.path.rstrip("/").endswith("/parent/push-devices"):
        return JSONResponse(status_code=422, content={"detail": "Invalid push enrollment request"})
    return await request_validation_exception_handler(request, exc)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_origin_regex=CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(TenantContextMiddleware)


@app.middleware("http")
async def super_admin_cors_security_guard(request: Request, call_next):
    if request.url.path.startswith("/api/v1/super-admin"):
        origin = request.headers.get("origin")
        if origin:
            allowed_super_admin = os.getenv("SUPER_ADMIN_ALLOWED_ORIGINS")
            if allowed_super_admin:
                allowed_list = [o.strip().rstrip("/") for o in allowed_super_admin.split(",") if o.strip()]
            else:
                allowed_list = [o.rstrip("/") for o in CORS_ORIGINS if o and "://*." not in o]

            norm_origin = origin.strip().rstrip("/")
            if norm_origin not in allowed_list:
                return JSONResponse(
                    status_code=403,
                    content={
                        "success": False,
                        "detail": "Forbidden: Cross-origin access to super-admin API from tenant origins is prohibited.",
                        "error": {
                            "code": "CORS_ORIGIN_DENIED",
                            "message": "Origin not authorized for super-admin control plane.",
                        },
                    },
                )
    return await call_next(request)

# Routes
app.include_router(auth_router, prefix="/api/v1/admin")
app.include_router(dashboard_router, prefix="/api/v1/admin")
app.include_router(admin_certificates_router, prefix="/api/v1/admin")
app.include_router(admin_communications_router, prefix="/api/v1/admin")
app.include_router(admin_communication_settings_router, prefix="/api/v1/admin")
app.include_router(admin_school_communications_router, prefix="/api/v1/admin")
app.include_router(admin_email_senders_router, prefix="/api/v1/admin")
app.include_router(admin_principal_router, prefix="/api/v1/admin")
app.include_router(subjects_router, prefix="/api/v1/admin")
app.include_router(principal_router, prefix="/api/v1/principal")
app.include_router(audit_router, prefix="/api/v1/admin")
app.include_router(academics_router, prefix="/api/v1/admin")
# Legacy prefix alias
app.include_router(academics_router, prefix="/api/v1/admin/academic")
app.include_router(context_router, prefix="/api/v1")
app.include_router(structure_router, prefix="/api/v1")
app.include_router(teachers_router, prefix="/api/v1")
app.include_router(students_router, prefix="/api/v1")
app.include_router(fee_heads_router, prefix="/api/v1")
app.include_router(fee_structures_router, prefix="/api/v1")
app.include_router(fee_ledgers_router, prefix="/api/v1")
app.include_router(fee_pos_router, prefix="/api/v1")
app.include_router(unified_auth_router, prefix="/api/v1")
app.include_router(preferences_router, prefix="/api/v1")
app.include_router(teacher_router, prefix="/api/v1")
app.include_router(student_router, prefix="/api/v1")
app.include_router(parent_router, prefix="/api/v1")
app.include_router(public_router, prefix="/api/v1")
app.include_router(email_verification_router, prefix="/api/v1")
app.include_router(ses_events_router, prefix="/api/v1")
app.include_router(storage_router, prefix="/api/v1")
app.include_router(super_admin_router, prefix="/api/v1")


@app.get("/health")
async def health_check():
    return {"status": "ok", "module": "academic_management"}
