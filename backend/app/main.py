"""
Invoflow API - Main FastAPI application.
"""

import asyncio
import logging
import traceback
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import Depends, FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware

from app.api import router as api_router
from app.core.config import get_settings
from app.core.database import Base, SessionLocal, add_missing_nullable_columns, engine, get_db
from app.core.db_errors import RETRY_AFTER_SECONDS, RetryableDatabaseError, retryable
from app.core.rate_limit import RATE_LIMITED_MESSAGE, RATE_LIMITS, limiter, retry_after_seconds
from app.core.startup import get_environment_status, run_startup_checks
from app.services.ocr import ocr_runtime_status, resolve_ocr_backend, tesseract_gap
from app.services.processing import read_receipt, stuck_document_ids

settings = get_settings()

if settings.sentry_dsn:
    import sentry_sdk

    # Errors only (no tracing): fits the free tier and sends no request bodies.
    sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.app_env, send_default_pii=False)

logging.basicConfig(
    level=logging.INFO if not settings.app_debug else logging.DEBUG,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def create_error_response(
    code: str,
    message: str,
    status_code: int,
    details: dict = None,
    headers: dict = None,
) -> JSONResponse:
    """Create a standardized error response."""
    content = {
        # Same key FastAPI's HTTPException uses, so clients read one field.
        "detail": message,
        "success": False,
        "error": {
            "code": code,
            "message": message,
            "timestamp": datetime.utcnow().isoformat(),
        },
    }
    if details:
        content["error"]["details"] = details

    return JSONResponse(status_code=status_code, content=content, headers=headers)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to all responses."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"

        if not settings.app_debug:
            response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"

        return response


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Log all incoming requests and responses."""

    async def dispatch(self, request: Request, call_next):
        import time

        start_time = time.time()
        logger.info(
            f"Request: {request.method} {request.url.path} "
            f"- Client: {request.client.host if request.client else 'unknown'}"
        )

        response = await call_next(request)
        duration = time.time() - start_time
        logger.info(
            f"Response: {request.method} {request.url.path} "
            f"- Status: {response.status_code} - Duration: {duration:.3f}s"
        )
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    run_startup_checks()
    # Local convenience only; real databases are built with `alembic upgrade head`.
    if settings.app_env == "development":
        Base.metadata.create_all(bind=engine)
        for column in add_missing_nullable_columns(engine):
            logger.info(f"Added missing local column {column}")
    backend = resolve_ocr_backend()
    logger.info("Invoflow API starting...")
    logger.info(
        f"Auth mock: {settings.auth_mock_mode}; "
        f"Storage mock: {settings.storage_mock_mode}; "
        f"OCR backend: {backend} (tesseract ready: {tesseract_gap() is None})"
    )
    env_status = get_environment_status()
    logger.info(f"Database: {env_status['database_type']}")
    # Receipts a restart interrupted mid-read are read again.
    with SessionLocal() as db:
        stuck = stuck_document_ids(db)
    if stuck:
        logger.info(f"Re-reading {len(stuck)} receipt(s) left in processing")
    resumed = [asyncio.create_task(read_receipt(SessionLocal, document_id)) for document_id in stuck]
    yield
    for task in resumed:
        task.cancel()
    logger.info("Invoflow API shutting down...")


app = FastAPI(
    title=settings.app_name,
    description="Invoice/receipt API for Portuguese small businesses (Invoflow)",
    version="0.2.0",
    lifespan=lifespan,
)

app.state.limiter = limiter


@app.exception_handler(RateLimitExceeded)
async def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded):
    seconds = retry_after_seconds(request) or 60
    return create_error_response(
        code="RATE_LIMITED",
        message=RATE_LIMITED_MESSAGE.format(seconds=seconds),
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        headers={"Retry-After": str(seconds)},
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    logger.warning(f"Validation error: {exc.errors()}")
    return create_error_response(
        code="VALIDATION_ERROR",
        message="Invalid request data",
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        # errors() can carry the raised exception in "ctx", which isn't JSON.
        details={"errors": jsonable_encoder(exc.errors(), custom_encoder={Exception: str})},
    )


@app.exception_handler(IntegrityError)
async def integrity_error_handler(request: Request, exc: IntegrityError):
    logger.error(f"Database integrity error: {exc}")
    return create_error_response(
        code="DATABASE_INTEGRITY_ERROR",
        message="Database constraint violation",
        status_code=status.HTTP_409_CONFLICT,
    )


@app.exception_handler(RetryableDatabaseError)
async def retryable_database_handler(request: Request, exc: RetryableDatabaseError):
    """Same envelope as operational_error_handler, for a route that caught the error."""
    logger.warning(f"Retryable database error ({exc.code}): {exc.detail}")
    return create_error_response(
        code=exc.code,
        message=str(exc.detail),
        status_code=exc.status_code,
        headers={"Retry-After": RETRY_AFTER_SECONDS},
    )


@app.exception_handler(OperationalError)
async def operational_error_handler(request: Request, exc: OperationalError):
    found = retryable(exc)
    if found is None:
        return await sqlalchemy_error_handler(request, exc)
    code, message = found
    logger.warning(f"Retryable database error ({code}): {exc}")
    return create_error_response(
        code=code,
        message=message,
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        headers={"Retry-After": RETRY_AFTER_SECONDS},
    )


@app.exception_handler(SQLAlchemyError)
async def sqlalchemy_error_handler(request: Request, exc: SQLAlchemyError):
    logger.error(f"Database error: {exc}")
    return create_error_response(
        code="DATABASE_ERROR",
        message="A database error occurred",
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError):
    # The message can describe internals (parsing, storage keys); log it, don't return it.
    logger.warning(f"Value error: {exc}")
    return create_error_response(
        code="INVALID_VALUE",
        message="Invalid value in request",
        status_code=status.HTTP_400_BAD_REQUEST,
    )


@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception: {exc}\n{traceback.format_exc()}")
    if settings.app_debug:
        return create_error_response(
            code="INTERNAL_ERROR",
            message=str(exc),
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            details={"traceback": traceback.format_exc()},
        )
    return create_error_response(
        code="INTERNAL_ERROR",
        message="An unexpected error occurred",
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


class HideEfaturaWhenDisabled(BaseHTTPMiddleware):
    """The pull route is absent unless the flag is on. Every method is 404."""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path == "/api/efatura" or path.startswith("/api/efatura/"):
            if not get_settings().efatura_pull_enabled:
                return JSONResponse(
                    status_code=status.HTTP_404_NOT_FOUND,
                    content={"detail": "e-Fatura pull is disabled"},
                )
        return await call_next(request)


app.add_middleware(RequestLoggingMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(HideEfaturaWhenDisabled)

allowed_methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
allowed_headers = [
    "Authorization",
    "Content-Type",
    "X-Mock-User-Id",
    "X-Mock-User-Email",
    "X-Requested-With",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=allowed_methods,
    allow_headers=allowed_headers,
)

app.include_router(api_router, prefix=settings.api_prefix)


def custom_openapi():
    enabled = bool(get_settings().efatura_pull_enabled)
    if app.openapi_schema is not None and getattr(app, "_openapi_efatura", None) is enabled:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    )
    if not enabled:
        schema["paths"] = {
            path: item for path, item in schema.get("paths", {}).items() if "/efatura" not in path
        }
    app.openapi_schema = schema
    app._openapi_efatura = enabled
    return schema


app.openapi = custom_openapi


def _runtime_status_code(payload: dict) -> int:
    if payload["status"] == "degraded":
        return status.HTTP_503_SERVICE_UNAVAILABLE
    return status.HTTP_200_OK


@app.get("/")
async def root():
    runtime = ocr_runtime_status()
    return JSONResponse(
        status_code=_runtime_status_code(runtime),
        content={
            "name": settings.app_name,
            "product": "Invoflow",
            "version": "0.2.0",
            "status": runtime["status"],
            "ocr_backend": runtime["ocr_backend"],
            "mock_mode": {
                "auth": settings.auth_mock_mode,
                "storage": settings.storage_mock_mode,
                "ocr": runtime["ocr_backend"] == "mock",
            },
        },
    )


@app.get("/health")
async def health_check():
    payload = ocr_runtime_status()
    return JSONResponse(status_code=_runtime_status_code(payload), content=payload)


def _database_reachable(db: Session) -> bool:
    try:
        db.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        # The exception text can carry the host, user or SQL; log only its type.
        logger.warning("Readiness check: database unreachable (%s)", type(exc).__name__)
        return False


@app.get("/health/detailed")
@limiter.limit(RATE_LIMITS["health"])
def detailed_health_check(request: Request, db: Session = Depends(get_db)):
    """Readiness check: OCR runtime plus a database round trip. Full environment status is only returned in debug mode."""
    runtime = ocr_runtime_status()
    database_ok = _database_reachable(db)
    overall = runtime["status"] if database_ok else "degraded"
    code = _runtime_status_code({"status": overall})
    content = {
        "status": overall,
        "checks": {"database": "ok" if database_ok else "down"},
    }
    if settings.app_debug:
        content["environment"] = get_environment_status()
    else:
        content["message"] = "Detailed health checks disabled in production"
    return JSONResponse(status_code=code, content=content)
