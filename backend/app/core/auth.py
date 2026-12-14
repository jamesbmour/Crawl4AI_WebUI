"""Optional API key authentication for /api and /mcp endpoints."""
from __future__ import annotations

import os
from typing import Optional

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from . import settings as app_settings
from . import storage

# Paths that stay accessible without a bearer key (health probes + frontend assets)
_PUBLIC_PATHS = {"/api/health", "/docs", "/redoc", "/openapi.json"}


def extract_api_key(request: Request) -> Optional[str]:
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    xkey = request.headers.get("x-api-key")
    if xkey:
        return xkey.strip() or None
    return None


async def is_authorized(request: Request) -> bool:
    """Validate an incoming request against C4AI_API_KEY env var or stored api_keys."""
    cfg = app_settings.load_settings()
    env_key = os.environ.get("C4AI_API_KEY")
    enforced = bool(cfg.get("require_api_key")) or bool(env_key)
    if not enforced:
        return True

    raw = extract_api_key(request)
    if not raw:
        return False
    if env_key and raw == env_key:
        return True
    return await storage.verify_api_key(raw)


class ApiKeyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if request.method == "OPTIONS" or path in _PUBLIC_PATHS:
            return await call_next(request)
        if path.startswith("/api/") or path == "/mcp" or path.startswith("/mcp/"):
            if not await is_authorized(request):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Invalid or missing API key. Pass Authorization: Bearer <key> or X-API-Key."},
                )
        return await call_next(request)
