# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Crocbot X backend — FastAPI entrypoint.

Run locally:
    cd backend && ../.venv/bin/uvicorn app.main:app --reload --port 8000

Auth (C-2): every /api/v1/* route requires the CROCBOT_API_TOKEN
(see app/auth.py). /health and /ready stay public liveness/readiness
probes; /ready reports engine availability without probing the phone
(M-14) and never returns DB exception text (M-15).

v1 notes (see docs/BACKEND.md):
- Single-user service; bind to localhost locally and put Caddy + auth
  in front of it on the VPS before exposing it.
- /health is liveness (no DB), /ready checks the DB.
"""
from __future__ import annotations

import ipaddress
import time
import urllib.parse
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from .agent.engines import engine_status
from .config import settings
from .db import SessionLocal, init_db, seed_bots
from .observability import get_logger, log_event
from .routers import approvals, bots, chat, handoffs, media, metrics, rag, security_audit
from .security import RateLimiter

limiter = RateLimiter(settings.rate_limit_per_min)
logger = get_logger("crocbot")


def _fail_fast_on_empty_db_password() -> None:
    """Refuse to start when a Postgres DATABASE_URL has no password
    (L-12): an empty password in .env must fail here, loudly, instead
    of the API coming up against an unreachable or trust-auth DB."""
    url = settings.database_url
    scheme = url.split("://", 1)[0]
    if scheme != "postgres" and not scheme.startswith("postgresql"):
        return
    password = urllib.parse.urlparse(url).password
    if not password:
        raise RuntimeError(
            "DATABASE_URL is a Postgres URL with an empty password — "
            "set POSTGRES_PASSWORD / DATABASE_URL in .env (see .env.example)"
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    for warning in getattr(settings, 'posture_warnings', []):
        log_event(logger, 'warning', 'unsafe prod posture', detail=warning)
    _fail_fast_on_empty_db_password()
    init_db()
    db = SessionLocal()
    try:
        seed_bots(db)
    finally:
        db.close()
    yield


_docs_enabled = settings.enable_docs or (
    settings.env.strip().lower() in ("dev", "test")
    and settings.allow_insecure_dev_auth
)
app = FastAPI(
    title="Crocbot X", version="0.3.0", lifespan=lifespan,
    docs_url="/docs" if _docs_enabled else None,
    redoc_url="/redoc" if _docs_enabled else None,
    openapi_url="/openapi.json" if _docs_enabled else None,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "Authorization", "X-Crocbot-Token", "Idempotency-Key"],
)
app.include_router(chat.router)
app.include_router(security_audit.router)
app.include_router(bots.router)
app.include_router(handoffs.router)
app.include_router(approvals.router)
app.include_router(media.router)
app.include_router(media.ws_router)
app.include_router(metrics.router)
app.include_router(rag.router)

# Working chat UI (web/index.html, no build step). Served same-origin at
# /ui/ so the page can call /api/v1/* without CORS or a separate host.
# The design blueprint in ~/workspace/ts-spaces/crocbot-x/ is a
# document, not this UI — do not edit it here.
_WEB_DIR = Path(__file__).resolve().parents[2] / "web"
if _WEB_DIR.is_dir():
    app.mount("/ui", StaticFiles(directory=str(_WEB_DIR), html=True), name="ui")


def _is_trusted_proxy(host: str) -> bool:
    """ZD-011: XFF honoured only from an explicitly configured proxy
    IP/CIDR (CROCBOT_TRUSTED_PROXIES) or loopback in explicit dev.
    A merely-private client (LAN/container peer) is NOT trusted."""
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    for entry in settings.trusted_proxies:
        try:
            if addr in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue
    return addr.is_loopback and settings.env in ("dev", "test")


def _rate_limit_key(request: Request) -> str:
    host = request.client.host if request.client else "unknown"
    if _is_trusted_proxy(host):
        forwarded = request.headers.get("x-forwarded-for") or ""
        first = forwarded.split(",")[0].strip()[:64]
        try:
            return str(ipaddress.ip_address(first))
        except ValueError:
            pass
    return host


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    # M-11: the limit applies to every route that does work or exposes
    # data — all /api/v1/*, /ready (DB check) and /metrics — keyed per
    # real client (X-Forwarded-For from Caddy only — see
    # _is_trusted_proxy). Three no-cost, no-data routes are exempt:
    # /health (liveness — Docker HEALTHCHECK and the Security Auditor
    # poll it, and a 429 there would falsely mark the service down),
    # / (a constant service banner) and /ui/* (static files).
    path = request.url.path
    if request.method == "OPTIONS":
        return await call_next(request)  # CORS preflight (ZD-865)
    # Body cap (ZD-161/128): refuse oversized payloads before parsing.
    length = request.headers.get("content-length") or ""
    if length.isdigit() and int(length) > 262144:
        return JSONResponse(status_code=413, content={"detail": "request body too large"})
    if path not in ("/health", "/") and not path.startswith("/ui"):
        authed = bool(request.headers.get("authorization") or request.headers.get("x-crocbot-token"))
        bucket = ("auth:" if authed else "anon:") + _rate_limit_key(request)
        weight = 5 if path == "/api/v1/chat" and request.method == "POST" else 1
        for _ in range(weight):
            if not limiter.allow(bucket):
                return JSONResponse(status_code=429, content={"detail": "rate limit exceeded"},
                                    headers={"Retry-After": "60"})
    return await call_next(request)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    """Security headers on every response (M-17)."""
    response = await call_next(request)
    response.headers["Strict-Transport-Security"] = (
        "max-age=31536000; includeSubDomains"
    )
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; frame-ancestors 'none'; base-uri 'self'"
    )
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response



@app.get("/")
def root():
    body = {"service": "crocbot-x", "health": "/health"}  # ZD-181 minimal
    if _docs_enabled:
        body["docs"] = "/docs"
    return body


@app.get("/health")
def health():
    return {"status": "ok", "service": "crocbot-x"}


@app.get("/ready")
def ready():
    try:
        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
        finally:
            db.close()
    except Exception as exc:
        # Generic detail (M-15): never return DB exception text.
        log_event(logger, "warning", "readiness check failed",
                  error=type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content={"status": "not ready", "detail": "database unavailable"},
        )
    return {"status": "ready"}  # ZD-639: no engine/config detail unauth
