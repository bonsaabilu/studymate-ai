"""StudyMate AI — FastAPI application entry point.

Creates the app, opens the SQLite database, recovers any unfinished ingestion
jobs from a previous run, registers the API routers and serves the frontend.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.config import BASE_DIR, get_settings
from app.database import init_db
from app.rag.ingestion import requeue_unfinished_documents
from app.routers import admin, agent, auth, chat, documents, health, profile, study
from app.services.admin import ensure_seed_admin
from app.services.agent import AgentError
from app.services.gemini import GeminiError, GeminiNotConfigured
from app.services.study import StudyError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("studymate")

FRONTEND_DIR = BASE_DIR / "frontend"
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown tasks."""
    init_db()
    # Re-queue documents that were still being indexed when the server stopped.
    requeue_unfinished_documents()
    # Optional: promote the account named by ADMIN_EMAIL (no-op when unset).
    seeded = ensure_seed_admin()
    if seeded:
        logger.info("Administrator role ensured for %s", seeded)
    logger.info(
        "%s v%s ready (Gemini configured: %s)",
        settings.app_name,
        __version__,
        bool(settings.gemini_api_key),
    )
    yield


app = FastAPI(
    title=settings.app_name,
    description="A RAG-powered study assistant with local embeddings and Gemini generation.",
    version=__version__,
    lifespan=lifespan,
    # This project does not use OpenTelemetry. Turning FastAPI's native
    # telemetry off also avoids a clash with the installed opentelemetry-api.
    telemetry={"tracing": False, "metrics": False, "logs": False},
)

# Allow the frontend to call the API from any origin during local development.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Friendly JSON errors -------------------------------------------------- #
@app.exception_handler(GeminiNotConfigured)
async def _handle_not_configured(request: Request, exc: GeminiNotConfigured) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(GeminiError)
async def _handle_gemini_error(request: Request, exc: GeminiError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(StudyError)
async def _handle_study_error(request: Request, exc: StudyError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(AgentError)
async def _handle_agent_error(request: Request, exc: AgentError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


# --- API routes ------------------------------------------------------------ #
app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(profile.router)
app.include_router(health.router)
app.include_router(documents.router)
app.include_router(chat.router)
app.include_router(study.router)
app.include_router(agent.router)


# --- Uploaded profile pictures -------------------------------------------- #
# Only the avatar folder is exposed (never the uploads folder or the database),
# so ``User.avatar_url`` ("/media/avatars/<file>") resolves to a public image.
settings.avatar_dir.mkdir(parents=True, exist_ok=True)
app.mount("/media/avatars", StaticFiles(directory=str(settings.avatar_dir)), name="avatars")


# --- Frontend -------------------------------------------------------------- #
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(str(FRONTEND_DIR / "index.html"))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)
