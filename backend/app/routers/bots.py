# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Bots roster router: list / get / create / update / delete.

Hidden bots are excluded from the list by default (?include_hidden=true
shows them). Time Auditor is the first bot; its mode is set in the
seed (see app/db.py SEED_BOTS): daily background, quiet, log-only,
plus on-demand. It never asks permission, never interrupts, never
messages anyone.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ..auth import require_auth
from ..db import Bot, get_db, list_bots
from ..memory import NOTE_KINDS, append_memory_note, export_memory, read_memory

router = APIRouter(
    prefix="/api/v1/bots", tags=["bots"],
    dependencies=[Depends(require_auth)],
)


_BOT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_SCHEDULE_MODES = frozenset({"on_demand", "daily_background+on_demand",
                             "hourly_background+on_demand", "weekly_background+on_demand"})


def _validate_bot_fields(id=None, name=None, schedule_mode=None, tools=None):
    if id is not None and not _BOT_ID_RE.match(id):
        raise HTTPException(status_code=400, detail="bot id must be lowercase slug <=64")
    if name is not None and not name.strip():
        raise HTTPException(status_code=400, detail="bot name must not be blank")
    if schedule_mode is not None and schedule_mode not in _SCHEDULE_MODES:
        raise HTTPException(status_code=400, detail=f"unknown schedule_mode {schedule_mode!r}")
    if tools is not None and (len(tools) > 32 or any(len(x) > 64 for x in tools)):
        raise HTTPException(status_code=400, detail="tools capped at 32 x 64 chars")


class BotCreate(BaseModel):
    id: str = Field(..., max_length=64)
    name: str = Field(..., max_length=128)
    description: str = Field(default="", max_length=2000)
    model: str = Field(default="grok-4.3", max_length=64)
    system_prompt: str = Field(default="", max_length=20000)
    tools: list[str] = Field(default=[], max_length=32)
    approval_required: bool = True
    hidden: bool = False
    schedule_mode: str = Field(default="on_demand", max_length=64)
    schedule_cron: str = Field(default="", max_length=64)
    asks_permission: bool = True
    interrupts_user: bool = False
    messages_others: bool = False
    owner: str = Field(default="", max_length=128)


class BotUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    description: str | None = Field(default=None, max_length=2000)
    model: str | None = Field(default=None, max_length=64)
    system_prompt: str | None = Field(default=None, max_length=20000)
    tools: list[str] | None = Field(default=None, max_length=32)
    approval_required: bool | None = None
    hidden: bool | None = None
    schedule_mode: str | None = None
    schedule_cron: str | None = None
    asks_permission: bool | None = None
    interrupts_user: bool | None = None
    messages_others: bool | None = None
    owner: str | None = None


def _out(bot: Bot) -> dict:
    return {
        "id": bot.id, "name": bot.name, "description": bot.description,
        "model": bot.model, "system_prompt": bot.system_prompt,
        "tools": bot.tools or [], "approval_required": bot.approval_required,
        "hidden": bot.hidden, "schedule_mode": bot.schedule_mode,
        "schedule_cron": bot.schedule_cron, "asks_permission": bot.asks_permission,
        "interrupts_user": bot.interrupts_user, "messages_others": bot.messages_others,
        "owner": bot.owner,
    }


@router.get("")
def get_bots(include_hidden: bool = False, limit: int = 50, offset: int = 0,
             db: Session = Depends(get_db)):
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    return [_out(b) for b in list_bots(db, include_hidden=include_hidden, limit=limit, offset=offset)]


@router.get("/{bot_id}")
def get_bot(bot_id: str, db: Session = Depends(get_db)):
    bot = db.get(Bot, bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail=f"bot {bot_id!r} not found")
    return _out(bot)


class MemoryNote(BaseModel):
    note: str = Field(..., max_length=2000)
    kind: str = Field(default="note", max_length=32)


@router.get("/{bot_id}/memory")
def get_bot_memory(bot_id: str, db: Session = Depends(get_db)):
    """Plain-file memory for a bot (data/memory/<bot-id>.md)."""
    bot = db.get(Bot, bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail=f"bot {bot_id!r} not found")
    return {"bot_id": bot_id, "content": read_memory(bot_id)}


@router.post("/{bot_id}/memory")
def add_bot_memory(bot_id: str, body: MemoryNote, db: Session = Depends(get_db)):
    bot = db.get(Bot, bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail=f"bot {bot_id!r} not found")
    if body.kind not in NOTE_KINDS:
        raise HTTPException(status_code=400, detail=f"unknown kind {body.kind!r}")
    try:
        content = append_memory_note(bot_id, body.note, kind=body.kind)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"bot_id": bot_id, "content": content}


@router.post("/{bot_id}/memory/export")
def export_bot_memory(bot_id: str, db: Session = Depends(get_db)):
    """(Re)write the bot's plain-file memory from its profile + notes."""
    bot = db.get(Bot, bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail=f"bot {bot_id!r} not found")
    content = export_memory(bot_id, {
        "name": bot.name, "model": bot.model, "description": bot.description})
    return {"bot_id": bot_id, "content": content}


@router.post("")
def create_bot(body: BotCreate, db: Session = Depends(get_db)):
    _validate_bot_fields(body.id, body.name, body.schedule_mode, body.tools)
    if db.get(Bot, body.id) is not None:
        raise HTTPException(status_code=409, detail=f"bot {body.id!r} already exists")
    from ..models import validate_model

    try:
        validate_model(body.model)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    bot = Bot(**body.model_dump())
    db.add(bot)
    db.commit()
    db.refresh(bot)
    return _out(bot)


@router.put("/{bot_id}")
def update_bot(bot_id: str, body: BotUpdate, db: Session = Depends(get_db)):
    bot = db.get(Bot, bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail=f"bot {bot_id!r} not found")
    _validate_bot_fields(name=body.name, schedule_mode=body.schedule_mode, tools=body.tools)
    for key, value in body.model_dump(exclude_unset=True).items():
        if key == "model" and value is not None:
            from ..models import validate_model

            try:
                validate_model(value)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        setattr(bot, key, value)
    db.commit()
    db.refresh(bot)
    return _out(bot)


@router.delete("/{bot_id}")
def delete_bot(bot_id: str, db: Session = Depends(get_db)):
    bot = db.get(Bot, bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail=f"bot {bot_id!r} not found")
    db.delete(bot)
    db.commit()
    return {"deleted": bot_id}


@router.post("/{bot_id}/unpause")
def unpause_bot(bot_id: str, db: Session = Depends(get_db)):
    """ZD-739: founder unpause route for crash-loop-paused bots."""
    bot = db.get(Bot, bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail=f"bot {bot_id!r} not found")
    bot.paused = False
    bot.paused_reason = ""
    db.commit()
    return _out(bot)
