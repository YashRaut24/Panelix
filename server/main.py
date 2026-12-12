import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .auth import auth_router
from .routes import router as sessions_router, rubrics_router

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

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
    origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
    return origins or list(DEFAULT_CORS_ORIGINS)


def _should_serve_client_dist() -> bool:
    raw = os.getenv("SERVE_CLIENT_DIST", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _get_client_dist_dir() -> Path:
    configured = os.getenv("CLIENT_DIST_DIR")
    if configured and configured.strip():
        return Path(configured).resolve()
    return (BASE_DIR / "client" / "dist").resolve()


app = FastAPI(title=os.getenv("APP_NAME", "Terravyn API"))

app.add_middleware(
    CORSMiddleware,
    allow_origins=_parse_cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["X-Total-Count", "Retry-After"],
)

app.include_router(auth_router)
app.include_router(sessions_router)
app.include_router(rubrics_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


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
