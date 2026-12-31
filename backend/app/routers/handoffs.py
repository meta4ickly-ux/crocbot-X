# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Bot-to-bot handoffs: one bot passes a task to another, logged.

A handoff is a record, not an execution. The receiving bot still runs
through the normal loop — judge, guardrails, approval gate — when it
picks the task up. Nothing here moves money or sends anything outward.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth import require_auth
from ..db import Bot, Handoff, _utcnow, get_db
from ..observability import get_logger, log_event

logger = get_logger("crocbot.handoffs")
router = APIRouter(
    prefix="/api/v1/handoffs", tags=["handoffs"],
    dependencies=[Depends(require_auth)],
)


class HandoffCreate(BaseModel):
    from_bot_id: str = Field(..., max_length=64)
    to_bot_id: str = Field(..., max_length=64)
    task: str = Field(..., max_length=4000)
    run_id: str | None = Field(default=None, max_length=64)


def _out(h: Handoff) -> dict:
    return {
        "id": h.id, "from_bot_id": h.from_bot_id, "to_bot_id": h.to_bot_id,
        "task": h.task, "status": h.status, "run_id": h.run_id,
        "created_at": h.created_at.isoformat() if h.created_at else None,
        "completed_at": h.completed_at.isoformat() if h.completed_at else None,
    }


@router.post("")
def create_handoff(body: HandoffCreate, db: Session = Depends(get_db),
                   idempotency_key: str | None = Header(default=None, max_length=128)):
    if not (body.task or "").strip():
        raise HTTPException(status_code=400, detail="task must not be empty")
    if body.from_bot_id == body.to_bot_id:
        raise HTTPException(status_code=400, detail="a bot cannot hand off to itself")
    for bot_id in (body.from_bot_id, body.to_bot_id):
        if db.get(Bot, bot_id) is None:
            raise HTTPException(status_code=404, detail=f"bot {bot_id!r} not found")
    if body.run_id:
        from ..db import Run
        run = db.get(Run, body.run_id)
        if run is None or run.bot_id not in (body.from_bot_id, None):
            raise HTTPException(status_code=400, detail="run_id does not belong to from_bot")
    if idempotency_key:
        existing = (db.query(Handoff)
                    .filter(Handoff.task == body.task.strip(),
                            Handoff.from_bot_id == body.from_bot_id,
                            Handoff.to_bot_id == body.to_bot_id,
                            Handoff.status == "pending").first())
        # Idempotency-Key retry returns the pending original (ZD-871).
        if existing is not None:
            return _out(existing)
    handoff = Handoff(from_bot_id=body.from_bot_id, to_bot_id=body.to_bot_id,
                      task=body.task.strip(), run_id=body.run_id)
    db.add(handoff)
    db.commit()
    db.refresh(handoff)
    log_event(logger, "info", "handoff created", bot_id=body.from_bot_id,
              run_id=handoff.run_id or "", handoff_id=handoff.id,
              to_bot_id=body.to_bot_id, task=body.task.strip()[:200])
    return _out(handoff)


@router.get("")
def list_handoffs(to_bot_id: str | None = None, from_bot_id: str | None = None,
                  status: str | None = None, limit: int = 50, offset: int = 0,
                  db: Session = Depends(get_db)):
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    query = db.query(Handoff).order_by(Handoff.status.asc(), Handoff.created_at.asc(), Handoff.id.asc())  # oldest pending first (ZD-1030)
    if to_bot_id:
        query = query.filter(Handoff.to_bot_id == to_bot_id)
    if from_bot_id:
        query = query.filter(Handoff.from_bot_id == from_bot_id)
    if status:
        if status not in ("pending", "completed", "failed"):
            raise HTTPException(status_code=400, detail=f"unknown status {status!r}")
        query = query.filter(Handoff.status == status)
    return [_out(h) for h in query.limit(limit).offset(offset).all()]


@router.get("/{handoff_id}")
def get_handoff(handoff_id: str, db: Session = Depends(get_db)):
    handoff = db.get(Handoff, handoff_id)
    if handoff is None:
        raise HTTPException(status_code=404, detail="handoff not found")
    return _out(handoff)


def _finish(handoff_id: str, status: str, db: Session) -> dict:
    handoff = db.get(Handoff, handoff_id)
    if handoff is None:
        raise HTTPException(status_code=404, detail="handoff not found")
    # CAS (ZD-259): only one of complete/fail wins.
    from sqlalchemy import update as _update
    result = db.execute(_update(Handoff).where(
        Handoff.id == handoff_id, Handoff.status == "pending")
        .values(status=status, completed_at=_utcnow()))
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"handoff already {handoff.status}")
    db.commit()
    db.refresh(handoff)
    log_event(logger, "info", f"handoff {status}", bot_id=handoff.to_bot_id,
              run_id=handoff.run_id or "", handoff_id=handoff.id)
    return _out(handoff)


@router.post("/{handoff_id}/complete")
def complete_handoff(handoff_id: str, db: Session = Depends(get_db)):
    return _finish(handoff_id, "completed", db)


@router.post("/{handoff_id}/fail")
def fail_handoff(handoff_id: str, db: Session = Depends(get_db)):
    return _finish(handoff_id, "failed", db)
