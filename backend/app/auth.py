"""In-app auth (C-2): token-based, fail closed in prod.

One shared API token from the environment (``CROCBOT_API_TOKEN``),
compared in constant time. Every ``/api/v1/*`` router depends on
:func:`require_auth`; the returned identity is the authenticated
identity — the budget (H-2) and the approval gate (H-1) are keyed to
it, never to a client-supplied string.

Local dev (``CROCBOT_ENV`` anything but ``prod``) with no token set
is loopback-only by default (``CROCBOT_HOST`` defaults to
``127.0.0.1``) and is allowed through so the test suite and local
development work without a token. In ``prod`` with no token set, all
``/api/v1/*`` calls fail closed with 503 — the deployer must set the
token on the VPS before the API serves anything.

The web UI (``web/index.html``) prompts for the token once per
browser session, keeps it in ``sessionStorage`` (cleared when the tab
closes), and sends it as ``Authorization: Bearer <token>`` on every
API call. ``X-Crocbot-Token`` is accepted as well, for curl.
"""
from __future__ import annotations

import hmac

from fastapi import HTTPException, Request, WebSocket

from .config import settings

# Single-user service: the authenticated identity is always the founder.
AUTHENTICATED_IDENTITY = "founder"


def _presented_token(request: Request) -> str:
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (request.headers.get("x-crocbot-token") or "").strip()


def require_auth(request: Request) -> str:
    """FastAPI dependency: the authenticated identity, or 401/503.

    Returns ``"founder"`` for the single shared token. Raises 401
    when a token is configured and the presented one does not match
    (constant-time compare), and 503 in prod when no token is
    configured at all.
    """
    token = settings.api_token
    if not token:
        if settings.env.strip().lower() == "prod":
            raise HTTPException(
                status_code=503,
                detail="authentication is not configured (set CROCBOT_API_TOKEN)",
            )
        return AUTHENTICATED_IDENTITY
    presented = _presented_token(request)
    if not presented or not hmac.compare_digest(presented, token):
        raise HTTPException(
            status_code=401,
            detail="unauthorized",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return AUTHENTICATED_IDENTITY


def websocket_authorized(websocket: WebSocket) -> bool:
    """Same check for a WebSocket handshake (no HTTPException there)."""
    token = settings.api_token
    if not token:
        return settings.env.strip().lower() != "prod"
    auth = (websocket.headers.get("authorization") or "").strip()
    presented = ""
    if auth.lower().startswith("bearer "):
        presented = auth[7:].strip()
    else:
        presented = (websocket.headers.get("x-crocbot-token") or "").strip()
    return bool(presented) and hmac.compare_digest(presented, token)
