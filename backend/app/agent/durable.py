# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Durable runs — the Pi Durable pattern, ported to Python/SQLite.

What Pi Durable does (sources: Pi Durable 1.5 changelog,
Agents SDK 0.33):
- Every model request and tool call becomes a small task that saves a
  checkpoint BEFORE the agent moves on.
- State lives in durable storage (Pi: SQLite tables prefixed ``pi_``;
  here: the ``runs`` / ``run_steps`` tables) so a new process can open
  the same storage and continue from the last checkpoint.
- Completed steps reuse their recorded results after a restart;
  interrupted steps run again. A step that crashes the process every
  time is ended after a restart limit (Pi default: 5).
- ``session.continue()`` starts a new run from the existing transcript
  without a new user message; runs report an explicit stop reason
  (turn_limit / restart_limit / completed / interrupted / error).
- Streaming updates are persisted in batches (Pi 1.5: ~1s batches,
  ~27x fewer SQLite transactions); a crash can lose ~1s of streamed
  output. We do the same: the JSONL run log is flushed per step, not
  per token.
- Gaps Pi Durable does NOT solve (Pi Durable docs say so plainly):
  no built-in tool approval step — our approval gate sits on top of
  the journal, it is not part of it. Pi Durable is experimental and
  its API can change in minor releases; Pi 1.5 data cannot be read by
  Pi 1.4.

Decision (Dec 2026, "our code" Phase 1): Pi runs as a LOCAL
subprocess — already the ``pi`` engine — never on Cloudflare.
No Cloudflare Durable Objects, no Cloudflare hosting for the agent
runtime. The old docs note suggesting Pi in a Cloudflare Durable
Object was deleted so the dependency is not built by accident later.

Our port: same journal semantics, same restart limit (5), same stop
reasons, same replay rule — completed replayable steps are re-used,
never re-executed. Non-replayable steps (a live tool call that already
had a side effect) are marked as such and reported, not silently
re-run.
"""
from __future__ import annotations

import datetime as dt
import json
import os

from sqlalchemy.orm import Session

from ..config import settings
from ..db import Run, RunStep, _utcnow
from ..security import redact

RESTART_LIMIT = 5  # Pi Durable default
STOP_REASONS = ("completed", "turn_limit", "restart_limit", "interrupted", "error", "awaiting_approval")


def _redact_payload(payload: dict) -> dict:
    """Redact anything credential-shaped from a journal payload (L-10).

    The payload is serialized, redacted as text, and parsed back, so
    secrets are stripped from nested strings too — a pasted key in
    chat never persists in the run journal.
    """
    try:
        return json.loads(redact(json.dumps(payload)))
    except (ValueError, TypeError):
        return payload


def create_run(db: Session, *, conversation_id: str | None, bot_id: str | None,
               engine: str, model: str) -> Run:
    run = Run(conversation_id=conversation_id, bot_id=bot_id, engine=engine, model=model)
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def checkpoint(db: Session, run: Run, seq: int, kind: str, payload: dict,
               *, replayable: bool = True, status: str = "completed") -> RunStep:
    """Save one step BEFORE moving on. This is the durability primitive."""
    step = RunStep(run_id=run.id, seq=seq, kind=kind, payload=_redact_payload(payload),
                   status=status, replayable=replayable)
    db.add(step)
    run.steps_total = seq
    run.updated_at = _utcnow()
    db.commit()
    return step


def load_journal(db: Session, run_id: str) -> list[RunStep]:
    return list(
        db.query(RunStep).filter(RunStep.run_id == run_id).order_by(RunStep.seq).limit(1000).all()
    )


def finish_run(db: Session, run: Run, *, status: str, stop_reason: str) -> Run:
    run.status = status
    run.stop_reason = stop_reason
    run.updated_at = _utcnow()
    db.commit()
    db.refresh(run)
    return run


RESUMABLE = ("running", "awaiting_approval", "interrupted")


def resume_run(db: Session, run_id: str) -> tuple[Run, list[RunStep]]:
    """Reopen a run after a restart/interruption (Pi: resume()).

    Returns (run, completed replayable steps). Raises RuntimeError if
    the restart limit is hit — the run is then ended with stop reason
    restart_limit instead of being retried forever.
    """
    run = db.get(Run, run_id)
    if run is None:
        raise ValueError(f"unknown run {run_id!r}")
    if run.status not in RESUMABLE:  # ZD-697 terminal never resurrects
        raise RuntimeError(f"run {run_id} is {run.status} (terminal, not resumable)")
    if (run.restart_count or 0) >= RESTART_LIMIT:
        finish_run(db, run, status="failed", stop_reason="restart_limit")
        raise RuntimeError(
            f"run {run_id} hit the restart limit ({RESTART_LIMIT}); "
            "ended with stop_reason=restart_limit"
        )
    # CAS lease (ZD-333): concurrent resumes, exactly one claims.
    from sqlalchemy import update as _u
    result = db.execute(_u(Run).where(
        Run.id == run_id, Run.status.in_(RESUMABLE),
        Run.restart_count == (run.restart_count or 0))
        .values(status="running", stop_reason=None,
                restart_count=(run.restart_count or 0) + 1,
                updated_at=_utcnow()))
    if result.rowcount != 1:
        db.rollback()
        raise RuntimeError(f"run {run_id} resume already claimed (409)")
    db.commit()
    db.refresh(run)
    steps = [s for s in load_journal(db, run_id) if s.status == "completed" and s.replayable]
    return run, steps


def continue_run(db: Session, run_id: str) -> tuple[Run, list[RunStep]]:
    """Pi's session.continue(): new run from the existing transcript,
    without a new user message. Same as resume_run here."""
    return resume_run(db, run_id)


def run_log_path(run_id: str) -> str:
    """Per-run JSONL log (flushed per step, not per token)."""
    directory = os.path.join(settings.data_dir, "runs")
    os.makedirs(directory, exist_ok=True)
    return os.path.join(directory, f"{run_id}.jsonl")


def append_run_log(run_id: str, record: dict) -> None:
    """Append one JSONL line to the run log. The line is redacted
    before writing (L-10) — callers no longer need to redact first."""
    path = run_log_path(run_id)
    with open(path, "a", encoding="utf-8") as fh:
        line = json.dumps({**record, "ts": dt.datetime.now(dt.timezone.utc).isoformat()})
        fh.write(redact(line) + "\n")
