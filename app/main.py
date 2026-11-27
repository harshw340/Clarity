"""Clarity application factory."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from urllib.parse import urlparse

from .config import ROOT, Settings
from .db import Database
from .deps import Container, RateLimiter
from .routes import best_answers, chat, conversations, feedback, system
from .services.chat_service import ChatService
from .services.llm.factory import build_provider
from .services.research.search import build_search_provider

STATIC_DIR = ROOT / "static"
log = logging.getLogger("clarity")

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
)


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # Reject cross-site state-changing requests (CSRF) by comparing Origin with Host.
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin and urlparse(origin).netloc != request.headers.get("host", ""):
                return JSONResponse({"error": {"message": "Cross-site requests are not allowed."}}, status_code=403)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/") or request.url.path in ("/", "/index.html") or request.url.path.endswith((".js", ".css", ".html")):
            response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    db = Database(settings.database_path)
    llm = build_provider(settings)
    search = build_search_provider(settings)

    # Housekeeping: attachments that were uploaded but never sent.
    with db.session() as conn:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        conn.execute("DELETE FROM attachments WHERE message_id IS NULL AND created_at < ?", (cutoff,))
        conn.execute("UPDATE messages SET status = 'stopped' WHERE status = 'streaming'")

    app = FastAPI(title="Clarity", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.c = Container(settings, db, llm, search, ChatService(settings, db, llm, search))
    app.state.limiter = RateLimiter(settings.rate_limit_per_minute)
    app.add_middleware(SecurityMiddleware)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        return JSONResponse({"error": {"message": str(exc.detail)}}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(p) for p in first.get("loc", []) if p != "body")
        return JSONResponse({"error": {"message": f"Invalid request{': ' + field if field else ''} ({first.get('msg', 'invalid value')})."}}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception):
        log.exception("Unhandled error")
        return JSONResponse({"error": {"message": "Something went wrong on the server."}}, status_code=500)

    for module in (conversations, chat, feedback, best_answers, system):
        app.include_router(module.router)

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    return app
