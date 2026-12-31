# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""In-app auth (C-2): token-based, fail closed in prod.

One shared API token from the environment (``CROCBOT_API_TOKEN``),
compared in constant time. Every ``/api/v1/*`` router depends on
:func:`require_auth`; the returned identity is the authenticated
identity — the budget (H-2) and the approval gate (H-1) are keyed to
it, never to a client-supplied string.

Fail closed (ZD-012): with no token set, all ``/api/v1/*`` calls
get 503 in every env — including dev/staging/unknown — unless the
deployer explicitly opted into loopback dev
(``CROCBOT_ENV=dev|test`` + ``CROCBOT_ALLOW_INSECURE_DEV_AUTH=true``
+ loopback bind host + loopback client). A non-loopback bind such
as the Docker image's 0.0.0.0 therefore never serves an open API.

The web UI (``web/index.html``) prompts for the token once per
browser session, keeps it in ``sessionStorage`` (cleared when the tab
closes), and sends it as ``Authorization: Bearer <token>`` on every
API call. ``X-Crocbot-Token`` is accepted as well, for curl.
"""
from __future__ import annotations

import hmac
import ipaddress

from fastapi import HTTPException, Request, WebSocket

from .config import settings

# Single-user service: the authenticated identity is always the founder.
AUTHENTICATED_IDENTITY = "founder"


def _presented_token(request: Request) -> str:
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (request.headers.get("x-crocbot-token") or "").strip()


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host in ("localhost", "testclient"):  # testclient: in-process ASGI only
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _dev_bypass_allowed(client_host: str | None) -> bool:
    return (
        settings.env.strip().lower() in ("dev", "test")
        and bool(getattr(settings, "allow_insecure_dev_auth", False))
        and _is_loopback(settings.host.strip())
        and _is_loopback(client_host)
    )


def require_auth(request: Request) -> str:
    """FastAPI dependency: the authenticated identity, or 401/503.

    Returns ``"founder"`` for the single shared token. Raises 401
    when a token is configured and the presented one does not match
    (constant-time compare), and 503 in prod when no token is
    configured at all.
    """
    token = settings.api_token.strip()
    if not token:
        if _dev_bypass_allowed(request.client.host if request.client else None):
            return AUTHENTICATED_IDENTITY
        raise HTTPException(
            status_code=503,
            detail="authentication is not configured (set CROCBOT_API_TOKEN)",
        )
    presented = _presented_token(request)
    if not presented or len(presented) > 512 or not hmac.compare_digest(
            presented.encode('utf-8', 'replace'), token.encode('utf-8')):
        raise HTTPException(
            status_code=401,
            detail="unauthorized",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return AUTHENTICATED_IDENTITY


def websocket_authorized(websocket: WebSocket) -> bool:
    """Same check for a WebSocket handshake (no HTTPException there)."""
    token = settings.api_token.strip()
    if not token:
        return _dev_bypass_allowed(
            websocket.client.host if websocket.client else None
        )
    auth = (websocket.headers.get("authorization") or "").strip()
    presented = ""
    if auth.lower().startswith("bearer "):
        presented = auth[7:].strip()
    else:
        presented = (websocket.headers.get("x-crocbot-token") or "").strip()
    return bool(presented) and len(presented) <= 512 and hmac.compare_digest(
        presented.encode('utf-8', 'replace'), token.encode('utf-8'))
