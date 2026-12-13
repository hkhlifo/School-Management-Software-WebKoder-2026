from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.auth import router as auth_router
from app.api.payments import router as payments_router
from app.api.schools import router as schools_router
from app.core.config import settings
from app.core.login_throttle import RateLimitExceededError
from app.core.turnstile import CaptchaRequiredError
from app.db.init_db import init_and_bootstrap


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_and_bootstrap()
    yield


app = FastAPI(
    title="WebKoder School ERP Software - Super-Admin Control Plane API",
    version="1.0.0",
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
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


@app.middleware("http")
async def security_headers_guard(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(schools_router)
app.include_router(payments_router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "super_admin_control_plane"}
