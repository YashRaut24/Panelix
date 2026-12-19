import asyncio
import contextvars
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAIError
from pymongo.errors import PyMongoError

from . import db
from .auth import auth_router, validate_auth_configuration
from .llm import LLMConfigurationError, LLMServiceError, is_llm_configured
from .routes import map_llm_exception, router as sessions_router, rubrics_router

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_id",
    default="-",
)


class _RequestIdLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get("-")
        return True


def _configure_logging() -> None:
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        logging.basicConfig(
            level=os.getenv("LOG_LEVEL", "INFO").upper(),
            format="%(asctime)s %(levelname)s [request_id=%(request_id)s] %(name)s: %(message)s",
        )
    request_filter = _RequestIdLogFilter()
    for handler in root_logger.handlers:
        if not any(isinstance(f, _RequestIdLogFilter) for f in handler.filters):
            handler.addFilter(request_filter)


_configure_logging()
logger = logging.getLogger(__name__)

DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
]


def _parse_cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS")
    if raw is None or not raw.strip():
        return list(DEFAULT_CORS_ORIGINS)
    origins = [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip().rstrip("/")]
    return origins or list(DEFAULT_CORS_ORIGINS)


def _should_serve_client_dist() -> bool:
    raw = os.getenv("SERVE_CLIENT_DIST", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _get_client_dist_dir() -> Path:
    configured = os.getenv("CLIENT_DIST_DIR")
    if configured and configured.strip():
        return Path(configured).resolve()
    return (BASE_DIR / "client" / "dist").resolve()


_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


@asynccontextmanager
async def lifespan(application: FastAPI):
    validate_auth_configuration()
    ensure_on_startup = _bool_env("MONGODB_ENSURE_INDEXES_ON_STARTUP", True)
    if ensure_on_startup and not application.dependency_overrides:
        await asyncio.to_thread(db.ensure_indexes)
    try:
        yield
    finally:
        db.close_client()


_enable_docs = _bool_env("ENABLE_API_DOCS", True)
app = FastAPI(
    title=os.getenv("APP_NAME", "Panelix API"),
    lifespan=lifespan,
    docs_url="/docs" if _enable_docs else None,
    redoc_url="/redoc" if _enable_docs else None,
    openapi_url="/openapi.json" if _enable_docs else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_parse_cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Total-Count", "Retry-After", "X-Request-ID"],
)


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    incoming_id = request.headers.get("x-request-id", "").strip()
    req_id = incoming_id if _REQUEST_ID_PATTERN.match(incoming_id) else str(uuid4())
    token = request_id_var.set(req_id)
    started_at = time.perf_counter()
    try:
        response = await call_next(request)
        duration_ms = (time.perf_counter() - started_at) * 1000
        response.headers["X-Request-ID"] = req_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        logger.info(
            "%s %s -> %d (%.1fms)",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response
    finally:
        request_id_var.reset(token)


@app.exception_handler(PyMongoError)
async def handle_pymongo_error(request: Request, exc: PyMongoError) -> JSONResponse:
    req_id = request_id_var.get("-")
    logger.exception(
        "Database error on %s %s: %s",
        request.method,
        request.url.path,
        exc,
    )
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "detail": "Database service is temporarily unavailable. Please try again.",
            "request_id": req_id,
        },
        headers={"X-Request-ID": req_id},
    )


@app.exception_handler(OpenAIError)
@app.exception_handler(LLMConfigurationError)
@app.exception_handler(LLMServiceError)
async def handle_llm_error(request: Request, exc: Exception) -> JSONResponse:
    req_id = request_id_var.get("-")
    status_code, detail = map_llm_exception(exc)
    logger.exception(
        "LLM error (%d) on %s %s: %s",
        status_code,
        request.method,
        request.url.path,
        exc,
    )
    return JSONResponse(
        status_code=status_code,
        content={
            "detail": detail,
            "request_id": req_id,
        },
        headers={"X-Request-ID": req_id},
    )


@app.exception_handler(Exception)
async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    req_id = request_id_var.get("-")
    logger.exception(
        "Unhandled error on %s %s: %s",
        request.method,
        request.url.path,
        exc,
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": "An unexpected internal error occurred.",
            "request_id": req_id,
        },
        headers={"X-Request-ID": req_id},
    )


app.include_router(auth_router)
app.include_router(sessions_router)
app.include_router(rubrics_router)


@app.get("/health")
async def health() -> JSONResponse:
    db_ok, db_error = await asyncio.to_thread(db.ping_database)
    llm_configured = is_llm_configured()

    checks = {
        "database": "ok" if db_ok else (db_error or "error"),
        "llm": "configured" if llm_configured else "unconfigured",
    }
    healthy = db_ok and llm_configured
    return JSONResponse(
        status_code=(
            status.HTTP_200_OK
            if healthy
            else status.HTTP_503_SERVICE_UNAVAILABLE
        ),
        content={
            "status": "ok" if healthy else "degraded",
            "checks": checks,
        },
    )


def mount_frontend_dist(application: FastAPI, dist_dir: Path) -> bool:
    index_file = dist_dir / "index.html"
    if not index_file.is_file():
        return False

    dist_root = dist_dir.resolve()
    assets_dir = dist_root / "assets"
    if assets_dir.is_dir():
        application.mount(
            "/assets",
            StaticFiles(directory=str(assets_dir)),
            name="frontend-assets",
        )

    @application.get("/", include_in_schema=False)
    async def serve_spa_root() -> FileResponse:
        return FileResponse(index_file)

    @application.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa_fallback(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Not found",
            )
        candidate = (dist_root / full_path).resolve()
        if (
            full_path
            and candidate.is_relative_to(dist_root)
            and candidate.is_file()
        ):
            return FileResponse(candidate)
        return FileResponse(index_file)

    return True


if _should_serve_client_dist():
    mount_frontend_dist(app, _get_client_dist_dir())
