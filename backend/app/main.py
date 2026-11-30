import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse

from app import config
from app.db.database import test_connection
from app.routes import enroll
from app.routes import attendance
from app.routes import admin
from app.routes import batch_attendance
from app.routes import presence
from app.auth import router as auth_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

# Fail fast if secrets are missing or placeholders.
config.validate()

app = FastAPI(
    title="FaceAttend API: Unilorin Biometric Attendance",
    description="Biometric attendance API with offline presence evidence and human-reviewed exceptions.",
    version="2.0.0"
)

# -- CORS -------------------------------------------------------
# Never combine wildcard origins with credentials: browsers reject it and it
# is unsafe. If "*" is supplied, credentials are disabled.
_allow_all = "*" in config.CORS_ORIGINS

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=not _allow_all,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Attach conservative hardening headers to every response."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


# -- Routers ----------------------------------------------------
app.include_router(auth_router.router)
app.include_router(enroll.router)
app.include_router(attendance.router)
app.include_router(batch_attendance.router)
app.include_router(presence.router)
app.include_router(admin.router)


@app.get("/health")
def health_check():
    try:
        db_version = test_connection()
        return {"status": "ok", "database": db_version}
    except Exception as exc:  # pragma: no cover - exercised via integration
        logging.getLogger("faceattend.health").exception("Health check failed")
        return JSONResponse(
            status_code=503,
            content={"status": "error", "detail": "Database unavailable."},
        )


# -- Serve React build (production only) -----------------------
_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"

if _DIST.exists() and (_DIST / "index.html").exists():
    # Static assets (JS, CSS, icons, model weights, etc.)
    if (_DIST / "assets").exists():
        app.mount("/assets", StaticFiles(directory=str(_DIST / "assets")), name="assets")

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str, request: Request):
        dist_root = _DIST.resolve()

        # Serve real files (service worker, manifest, icons, model weights, ...)
        # from the build root, guarding against path traversal.
        candidate = (dist_root / full_path).resolve()
        try:
            candidate.relative_to(dist_root)
        except ValueError:
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        if candidate.is_file():
            return FileResponse(str(candidate))

        # API/sync clients (non-browser) asking for an unknown path get a real
        # 404 instead of the SPA shell. Browsers send Accept: text/html and are
        # given index.html so client-side routing keeps working.
        accept = request.headers.get("accept", "")
        if full_path and "text/html" not in accept:
            return JSONResponse(status_code=404, content={"detail": "Not Found"})

        return FileResponse(str(dist_root / "index.html"))
else:
    # Local dev: keep the old JSON root so /docs still works
    @app.get("/")
    def root():
        return {
            "system":      "FaceAttend: Offline-First Biometric Attendance",
            "institution": "University of Ilorin",
            "status":      "running in dev mode, no frontend build",
            "version":     "2.0.0",
        }
