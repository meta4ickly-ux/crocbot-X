# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Security Auditor router: run one audit now, read the last one.

Both endpoints are read-only — the audit checks, it never fixes.
A run records one memory line per check and an alert record per
WARN / FAIL; the founder reviews the log and decides.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..auth import require_auth
from ..db import Bot, get_db
from ..security_audit import BOT_ID, load_latest, run_and_log

router = APIRouter(
    prefix="/api/v1/bots/security-auditor", tags=["security-audit"],
    dependencies=[Depends(require_auth)],
)


def _require_bot(db: Session) -> Bot:
    bot = db.get(Bot, BOT_ID)
    if bot is None:
        raise HTTPException(status_code=404, detail=f"bot {BOT_ID!r} not found")
    return bot


@router.get("/audit")
def run_audit_now(db: Session = Depends(get_db)):
    """Run one hourly-style audit now (read-only) and return it."""
    _require_bot(db)
    return run_and_log(db=db)


@router.get("/audit/latest")
def latest_audit(db: Session = Depends(get_db)):
    """Last audit result, or 404 when no audit has run yet."""
    _require_bot(db)
    result = load_latest()
    if result is None:
        raise HTTPException(status_code=404, detail="no audit has run yet")
    return result
