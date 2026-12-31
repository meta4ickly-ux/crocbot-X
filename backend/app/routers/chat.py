# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Chat router: POST /api/v1/chat (SSE) + conversations + runs.

SSE event names match the design blueprint exactly: token,
tool_call, tool_result, citation, approval_required, done, error.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..agent import durable
from ..agent.loop import daily_budget_remaining, run_turn
from ..agent.tools import execute_tool
from ..auth import require_auth
from ..config import settings
from ..db import Approval, Conversation, Message, Run, _utcnow, get_db, list_bots
from ..models import RetiredModelError, validate_model

router = APIRouter(
    prefix="/api/v1", tags=["chat"],
    dependencies=[Depends(require_auth)],
)

# A conversation returns at most this many messages (M-15).
_MAX_MESSAGES_PER_CONVERSATION = 200


class ChatRequest(BaseModel):
    # No user_id field (H-2): the budget is keyed to the authenticated
    # identity, never to a client-supplied string.
    message: str = Field(..., max_length=settings.max_message_chars)
    conversation_id: str | None = None
    bot_id: str | None = None
    engine: str | None = None
    model: str = "grok-4.7"
    # Private RAG: answer from the local docs (see app/rag.py). Also
    # auto-triggers on doc-question phrases in the message.
    use_rag: bool = False


class MessageCreate(BaseModel):
    role: str = Field(default="user")
    content: str = Field(..., max_length=settings.max_message_chars)


class ConversationCreate(BaseModel):
    bot_id: str | None = None
    title: str | None = None


_sse_seq = 0


def _sse(event: dict) -> str:
    global _sse_seq
    _sse_seq += 1
    return f"id: {_sse_seq}\ndata: {json.dumps(event, allow_nan=False)}\n\n"  # ZD-388 ids


def _conversation_out(conv: Conversation, db: Session) -> dict:
    messages = list(reversed(
        db.query(Message).filter(Message.conversation_id == conv.id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(_MAX_MESSAGES_PER_CONVERSATION).all()))  # ZD-281 SQL limit
    return {
        "id": conv.id,
        "bot_id": conv.bot_id,
        "title": conv.title,
        "created_at": conv.created_at.isoformat() if conv.created_at else None,
        "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
        "messages": [
            {"id": m.id, "role": m.role, "content": m.content,
             "tool_calls": m.tool_calls, "citations": m.citations,
             "tokens": m.tokens, "cost_usd": m.cost_usd,
             "created_at": m.created_at.isoformat() if m.created_at else None}
            for m in messages
        ],
    }


@router.post("/chat")
async def chat(req: ChatRequest, db: Session = Depends(get_db),
               identity: str = Depends(require_auth)):
    # The xAI model registry applies only to xAI-backed engines
    # (muse default / xai). Other engines use their own models —
    # PocketPal uses a local GGUF id, Pi its own local model — so a
    # non-grok model name must not be rejected here.
    if (req.engine or "muse").lower() in ("muse", "xai"):
        try:
            validate_model(req.model)
        except RetiredModelError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    # H-2: the budget is keyed to the authenticated identity.
    if daily_budget_remaining(db, identity, settings.daily_budget_usd) <= 0:
        raise HTTPException(status_code=429, detail="daily budget exhausted ($0 left)")

    bot = None
    if req.bot_id:
        from ..db import Bot as _Bot
        bot = db.get(_Bot, req.bot_id)
        if bot is None:
            raise HTTPException(status_code=404, detail=f"bot {req.bot_id!r} not found")
        if bot.paused:
            raise HTTPException(
                status_code=423, detail=f"bot {req.bot_id!r} is paused: {bot.paused_reason}")
    if req.conversation_id:
        conversation = db.get(Conversation, req.conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        if req.bot_id and conversation.bot_id and conversation.bot_id != req.bot_id:
            raise HTTPException(status_code=409, detail="conversation is bound to another bot")
        if conversation.bot_id and not req.bot_id:
            from ..db import Bot as _Bot
            bot = db.get(_Bot, conversation.bot_id)
            if bot is not None and bot.paused:
                raise HTTPException(status_code=423, detail=f"bot {bot.id!r} is paused")
    else:
        conversation = Conversation(bot_id=req.bot_id, title=(req.message or "")[:80] or "New conversation")
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
    bot_name = bot.name if bot else "Crocbot X"
    system_prompt = bot.system_prompt if bot else ""

    user_message = Message(conversation_id=conversation.id, role="user", content=req.message)
    db.add(user_message)
    db.commit()

    async def stream():
        agen = run_turn(
            db, conversation=conversation, bot_id=req.bot_id or conversation.bot_id,
            bot_name=bot_name, system_prompt=system_prompt, user_text=req.message,
            engine_name=req.engine, model=req.model, user_id=identity,
            use_rag=req.use_rag,
        ).__aiter__()
        while True:
            try:
                event = await asyncio.wait_for(agen.__anext__(), timeout=15)
            except StopAsyncIteration:
                break
            except asyncio.TimeoutError:
                yield ": heartbeat\n\n"  # ZD-388
                continue
            yield _sse(event)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/conversations")
def get_conversations(limit: int = 50, offset: int = 0,
                      db: Session = Depends(get_db)):
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    convs = (
        db.query(Conversation).order_by(Conversation.updated_at.desc())
        .limit(limit).offset(offset).all()
    )
    return [_conversation_out(c, db) for c in convs]


@router.post("/conversations")
def create_conversation(body: ConversationCreate, db: Session = Depends(get_db)):
    if body.bot_id:
        from ..db import Bot as _Bot
        bot = db.get(_Bot, body.bot_id)
        if bot is None:
            raise HTTPException(status_code=404, detail=f"bot {body.bot_id!r} not found")
        if bot.paused:
            raise HTTPException(status_code=423, detail=f"bot {body.bot_id!r} is paused")
    conv = Conversation(bot_id=body.bot_id, title=(body.title or "New conversation")[:256])
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return _conversation_out(conv, db)


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, db: Session = Depends(get_db)):
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    return _conversation_out(conv, db)


@router.post("/conversations/{conversation_id}/messages")
def add_message(conversation_id: str, body: MessageCreate, db: Session = Depends(get_db)):
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    if body.role != "user":  # ZD-205 history role forging
        raise HTTPException(status_code=400, detail="role must be user (assistant/tool are server-written)")
    message = Message(conversation_id=conversation_id, role=body.role, content=body.content)
    db.add(message)
    conv.updated_at = _utcnow()
    db.commit()
    db.refresh(message)
    return {"id": message.id, "role": message.role, "content": message.content,
            "created_at": message.created_at.isoformat() if message.created_at else None}


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, db: Session = Depends(get_db)):
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    db.query(Message).filter(Message.conversation_id == conversation_id).delete()
    db.delete(conv)
    db.commit()
    return {"deleted": conversation_id}


@router.get("/runs/{run_id}")
def get_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    steps = durable.load_journal(db, run_id)
    return {
        "id": run.id, "conversation_id": run.conversation_id, "bot_id": run.bot_id,
        "engine": run.engine, "model": run.model, "status": run.status,
        "stop_reason": run.stop_reason, "restart_count": run.restart_count,
        "steps": [{"seq": s.seq, "kind": s.kind, "status": s.status,
                   "replayable": s.replayable, "payload": s.payload} for s in steps],
    }


@router.post("/runs/{run_id}/resume")
async def resume_run_endpoint(run_id: str, db: Session = Depends(get_db)):
    """Pi's session.continue(): resume a run from its journal.

    Completed replayable steps are re-used, never re-executed. If the
    run is awaiting an approval that has since been approved, the
    approved tool runs exactly once and the result is returned as an
    SSE tool_result + done.
    """
    _existing = db.get(Run, run_id)
    if _existing is not None and _existing.bot_id:
        from ..db import Bot as _Bot
        _bot = db.get(_Bot, _existing.bot_id)
        if _bot is not None and _bot.paused:
            raise HTTPException(status_code=423, detail=f"bot {_bot.id!r} is paused")
    if daily_budget_remaining(db, "founder", settings.daily_budget_usd) <= 0:
        raise HTTPException(status_code=429, detail="daily budget exhausted ($0 left)")
    try:
        run, steps = durable.resume_run(db, run_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    approval = (
        db.query(Approval).filter(Approval.run_id == run_id)
        .order_by(Approval.created_at.desc()).first()
    )

    async def stream():
        # Replay: emit the journal's completed steps as tool_results.
        for step in steps:
            if step.kind == "tool_result":
                yield _sse({"type": "tool_result", "tool": step.payload.get("tool"),
                            "result": step.payload.get("result"), "replayed": True})
        if approval is not None and approval.status == "approved":
            try:
                result = execute_tool(
                    approval.tool_name, approval.args or {},
                    workdir=settings.workdir, allowlist=settings.fetch_allowlist,
                    allow_shell=settings.allow_shell, approved=True,
                )
            except Exception:
                # Generic result (M-15): never surface tool/DB internals.
                result = {"error": "tool failed"}
            durable.checkpoint(db, run, (steps[-1].seq + 1) if steps else 1,
                               "tool_result", {"tool": approval.tool_name, "result": result})
            yield _sse({"type": "tool_result", "tool": approval.tool_name, "result": result})
            durable.finish_run(db, run, status="completed", stop_reason="completed")
            yield _sse({"type": "done", "text": "", "run_id": run.id, "resumed": True,
                        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}})
        elif approval is not None and approval.status in ("denied", "expired"):
            durable.finish_run(db, run, status="failed", stop_reason="denied")
            yield _sse({"type": "error", "detail": "approval denied/expired — action not run",
                        "run_id": run.id})
        elif approval is not None and approval.status == "pending":
            durable.finish_run(db, run, status="awaiting_approval", stop_reason="awaiting_approval")
            yield _sse({"type": "approval_required", "approval_id": approval.id,
                        "tool": approval.tool_name, "run_id": run.id})
            yield _sse({"type": "done", "text": "", "run_id": run.id, "status": "awaiting_approval",
                        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}})
        else:
            durable.finish_run(db, run, status="completed", stop_reason="completed")
            yield _sse({"type": "done", "text": "", "run_id": run.id, "resumed": True,
                        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}})

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
