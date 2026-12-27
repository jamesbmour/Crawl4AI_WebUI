"""Crawl4AI Web UI — FastAPI application."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import (
    analytics,
    ask,
    auth_profiles,
    collections,
    crawl,
    extraction,
    insights,
    jobs_api,
    keys_api,
    library,
    mcp_server,
    schedules,
    seed,
    settings_api,
    webhooks as webhooks_api,
)
from .core import crawler_pool, jobs, scheduler, storage, webhooks
from .core.auth import ApiKeyMiddleware
from .core.settings import ensure_dirs

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_dirs()
    await storage.get_db()
    await jobs.recover_interrupted()
    jobs.register_completion_hook(webhooks.on_job_finished)
    scheduler.start_scheduler()
    yield
    await scheduler.stop_scheduler()
    await jobs.stop_all()
    await crawler_pool.close_all()
    await storage.close_db()


app = FastAPI(title="Crawl4AI Web UI", lifespan=lifespan)

app.add_middleware(ApiKeyMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)
# Skips text/event-stream, so live progress is not buffered.
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)

app.include_router(insights.router, prefix="/api")
app.include_router(crawl.router, prefix="/api")
app.include_router(jobs_api.router, prefix="/api")
app.include_router(seed.router, prefix="/api")
app.include_router(extraction.router, prefix="/api")
app.include_router(ask.router, prefix="/api")
app.include_router(library.router, prefix="/api")
app.include_router(settings_api.router, prefix="/api")
app.include_router(collections.router, prefix="/api")
app.include_router(schedules.router, prefix="/api")
app.include_router(webhooks_api.router, prefix="/api")
app.include_router(auth_profiles.router, prefix="/api")
app.include_router(analytics.router, prefix="/api")
app.include_router(keys_api.router, prefix="/api")
app.include_router(mcp_server.router)


@app.get("/api/health")
async def health():
    return {"ok": True}


class HashedAssets(StaticFiles):
    """Vite puts a content hash in every asset name, so browsers never need to recheck one."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


# Serve the built frontend (production mode). In dev, Vite serves the UI.
if FRONTEND_DIST.is_dir():
    app.mount("/assets", HashedAssets(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    async def spa(path: str):
        target = FRONTEND_DIST / path
        if path and target.is_file():
            return FileResponse(target)
        return FileResponse(FRONTEND_DIST / "index.html")
