# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Memory, both ways.

1. Postgres/SQLite (the DB) is the searchable store — conversations,
   runs, approvals. That stays.
2. Plain files, one per bot under ``data/memory/<bot-id>.md``, are the
   portable store — SuperBot's pattern: rules and preferences as plain
   text a human can read, copy, and move. One line per note, newest at
   the bottom, timestamped UTC.

Files live under CROCBOT_DATA_DIR (``data/``), which is gitignored —
runtime memory is never committed. The code that writes them is.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import os
import re
import tempfile
from pathlib import Path

from .config import settings
from .security import redact

_BOT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
NOTE_KINDS = ("rule", "preference", "note", "turn")


def memory_dir() -> Path:
    path = Path(settings.data_dir) / "memory"
    path.mkdir(parents=True, exist_ok=True)
    return path


def memory_path(bot_id: str) -> Path:
    if not _BOT_ID_RE.match(bot_id or ""):
        raise ValueError(f"invalid bot id for a memory file: {bot_id!r}")
    return memory_dir() / f"{bot_id}.md"


MAX_MEMORY_BYTES = 262144


def read_memory(bot_id: str) -> str:
    path = memory_path(bot_id)
    if not path.exists() or path.is_symlink():
        return ""
    with path.open("rb") as fh:
        return fh.read(MAX_MEMORY_BYTES).decode("utf-8", "replace")


def append_memory_note(bot_id: str, note: str, kind: str = "note") -> str:
    """Append one timestamped line. Returns the full file content."""
    if kind not in NOTE_KINDS:
        raise ValueError(f"unknown memory kind {kind!r}")
    # L-10: redact before the write — a pasted key in a note never
    # persists in the plain-file memory.
    note = redact((note or "").strip())
    if not note:
        raise ValueError("memory note must not be empty")
    if "\n" in note or "\r" in note:
        raise ValueError("memory note must be a single line")
    if len(note) > 2000:
        raise ValueError("memory note capped at 2000 chars")
    path = memory_path(bot_id)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    line = f"- [{stamp}] ({kind}) {note}\n"
    # flock + O_EXCL first-create (ZD-260/920): no truncate/TOCTOU.
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        existing = fh.read(MAX_MEMORY_BYTES)
        if not existing:
            fh.write(f"# Memory — {bot_id}\n\n")
            existing = f"# Memory — {bot_id}\n\n"
        if len(existing.encode()) + len(line.encode()) > MAX_MEMORY_BYTES:
            raise ValueError("memory file cap reached; export/rotate first")
        # Idempotent retry (ZD-871): identical note as last line = no dup.
        if existing.rstrip().endswith(f"({kind}) {note}"):
            return existing
        fh.seek(0, os.SEEK_END)
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())
        return existing + line

def export_memory(bot_id: str, profile: dict | None = None) -> str:
    """(Re)write the bot's plain-file memory from its profile + notes.

    If the file already has notes, they are kept and the profile header
    is refreshed above them. If there is no file yet, one is created
    from the profile alone.
    """
    path = memory_path(bot_id)
    existing = read_memory(bot_id)
    # Preserve every line incl. manual rules/continuations (ZD-830);
    # strip only a prior generated profile header block.
    body_lines = [ln for ln in existing.splitlines()
                  if not ln.startswith(("Bot: ", "Model: ", "About: ", "# Memory —"))]
    existing_notes = "\n".join(body_lines).strip()
    def _clean(v):
        return redact(str(v or "")).replace("\r", " ").replace("\n", " ")[:500]
    header = f"# Memory — {bot_id}\n\n"
    if profile:
        header += (f"Bot: {_clean(profile.get('name', bot_id))}\n"
                   f"Model: {_clean(profile.get('model', ''))}\n"
                   f"About: {_clean(profile.get('description', ''))}\n\n")
    content = header + (existing_notes + "\n" if existing_notes else "")
    if len(content.encode()) > MAX_MEMORY_BYTES:
        content = content[:MAX_MEMORY_BYTES]
    # Atomic temp+replace (ZD-260): concurrent appends never clobbered
    # mid-write; appends after replace land in the new file.
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".mem-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return content

def record_turn(bot_id: str | None, verdict: str, cost_usd: float = 0.0) -> None:
    """One memory line per completed turn. Never breaks a turn."""
    if not bot_id:
        return
    try:
        append_memory_note(bot_id, f"turn: verdict={verdict} cost=${cost_usd:.2f}", kind="turn")
    except Exception:
        # Memory is a log, not a gate — a bad write must not fail a turn.
        pass
