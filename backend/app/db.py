# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Database: SQLAlchemy 2.0 models, engine, sessions, bot roster seed.

SQLite by default (local dev, file under CROCBOT_DATA_DIR / the
DATABASE_URL). Postgres on the VPS via
DATABASE_URL=postgresql+psycopg://... — same models, same schema, the
dialect is chosen by the URL. No auth tables in v1: single-user service
behind Caddy on the VPS; the deploy agent adds auth before exposing it.
"""
from __future__ import annotations

import datetime as dt
import os
import uuid

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


def _utcnow() -> dt.datetime:
    # Naive UTC internally; _as_naive_utc normalizes aware Postgres
    # read-backs before any comparison (ZD-504, no TypeError).
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _as_naive_utc(value):
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return value


class Bot(Base):
    __tablename__ = "bots"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str] = mapped_column(String(64), default="Qwen2.5-3B-Instruct-Q4_K_M")
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    tools: Mapped[list] = mapped_column(JSON, default=list)
    approval_required: Mapped[bool] = mapped_column(Boolean, default=True)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    # Schedule mode: "on_demand" or "daily_background+on_demand".
    schedule_mode: Mapped[str] = mapped_column(String(64), default="on_demand")
    schedule_cron: Mapped[str] = mapped_column(String(64), default="")
    # Behaviour flags. Time Auditor: all three False by founder decision.
    asks_permission: Mapped[bool] = mapped_column(Boolean, default=True)
    interrupts_user: Mapped[bool] = mapped_column(Boolean, default=False)
    messages_others: Mapped[bool] = mapped_column(Boolean, default=False)
    owner: Mapped[str] = mapped_column(String(128), default="")
    # Crash-loop guard (observability): paused by the backend when a
    # bot restarts too often; the founder unpauses it.
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    paused_reason: Mapped[str] = mapped_column(String(256), default="")


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: uuid.uuid4().hex)
    bot_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("bots.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(256), default="New conversation")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: uuid.uuid4().hex)
    conversation_id: Mapped[str] = mapped_column(String(64), ForeignKey("conversations.id"))
    role: Mapped[str] = mapped_column(String(32), nullable=False)  # user | assistant | tool
    content: Mapped[str] = mapped_column(Text, default="")
    tool_calls: Mapped[list] = mapped_column(JSON, default=list)
    citations: Mapped[list] = mapped_column(JSON, default=list)
    tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Run(Base):
    """Durable agent run (Pi Durable pattern — see app/agent/durable.py)."""
    __tablename__ = "runs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: uuid.uuid4().hex)
    conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    bot_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    engine: Mapped[str] = mapped_column(String(32), default="pocketpal")
    model: Mapped[str] = mapped_column(String(64), default="Qwen2.5-3B-Instruct-Q4_K_M")
    status: Mapped[str] = mapped_column(String(32), default="running")
    stop_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    restart_count: Mapped[int] = mapped_column(Integer, default=0)
    steps_total: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class RunStep(Base):
    """One checkpointed step of a run's journal. Completed replayable
    steps are re-used on resume, never re-executed."""
    __tablename__ = "run_steps"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("runs.id"))
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="completed")
    replayable: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: uuid.uuid4().hex)
    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("runs.id"))
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False)
    args: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class UsageDay(Base):
    __tablename__ = "usage_days"
    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    day: Mapped[str] = mapped_column(String(10), primary_key=True)  # YYYY-MM-DD UTC
    tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)


class ReviewAudit(Base):
    """Trust-layer audit log: every review request AND every decision.

    One row per event (requested / approved / denied / expired), with
    bot, action, target and reason. Nothing in this table is ever
    deleted by the backend.
    """
    __tablename__ = "review_audit"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    approval_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    bot_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    target: Mapped[str] = mapped_column(String(512), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    decided_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Handoff(Base):
    """Bot-to-bot handoff: one bot passes a task to another.

    Recorded in the DB and in the structured JSON log; nothing here
    moves money or sends anything outward — the receiving bot still
    goes through the normal loop, judge, and approval gate when it
    picks the task up.
    """
    __tablename__ = "handoffs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: uuid.uuid4().hex)
    from_bot_id: Mapped[str] = mapped_column(String(64), ForeignKey("bots.id"), nullable=False)
    to_bot_id: Mapped[str] = mapped_column(String(64), ForeignKey("bots.id"), nullable=False)
    task: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending")  # pending | completed | failed
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Alert(Base):
    """Observability alert: crash-loop, disk warn/critical, budget."""
    __tablename__ = "alerts"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: uuid.uuid4().hex)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    bot_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    severity: Mapped[str] = mapped_column(String(32), default="warn")
    message: Mapped[str] = mapped_column(Text, default="")
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class RagChunk(Base):
    """One Private RAG chunk: a heading/paragraph slice of a local
    doc, cited by source file + section + first line number. Local
    only — the seed docs are the repo's own public docs (see
    app/rag.py); no embeddings, no external calls, $0."""
    __tablename__ = "rag_chunks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(256), nullable=False)
    section: Mapped[str] = mapped_column(String(256), default="")
    line_start: Mapped[int] = mapped_column(Integer, default=1)
    text: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


def make_engine(database_url: str | None = None):
    url = database_url or settings.database_url
    if url.startswith("sqlite"):
        eng = create_engine(url, connect_args={"check_same_thread": False})
        from sqlalchemy import event
        @event.listens_for(eng, "connect")
        def _fk_on(dbapi_conn, _rec):  # ZD-713
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()
        return eng
    return create_engine(url, pool_pre_ping=True)


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def init_db() -> None:
    if settings.database_url.startswith("sqlite"):
        path = settings.database_url.split("sqlite:///")[-1]
        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, exist_ok=True)
    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# --- Bot roster seed -------------------------------------------------------
# 19-bot roster, revival applied Dec 11, 2026 (founder go): the Dec 6
# cut list was cancelled and the 13 cut/placeholder bots re-seeded with
# charters (agents-revived-dec11.md). Bot ids are stable — history
# references bot_id, so revived bots keep their old ids under new names.
# Team lives in the `owner` field: crocbot-roster (13), pilots-desk (3),
# open-loop-crew (1), creator-track (1, parked hidden), home-crew (1,
# parked hidden). Model labels tell the truth: Qwen on the Razr via
# PocketPal, or "rule-based" where no model runs. No grok label remains;
# Grok stays unwired (no key).

SEED_BOTS: list[dict] = [
    # --- Kept six (jobs unchanged, labels fixed) ---
    {
        "id": "time-auditor",
        "name": "Time Auditor",
        "description": (
            "Watches how time is spent, flags time leaks, logs them. "
            "Runs daily in the background, quiet, log-only, plus on-demand "
            "when the founder asks. It does not ask anyone anything, does not "
            "message or interrupt anyone, and does not ask the founder for "
            "permission each run. The founder reviews the log when he wants."
        ),
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": (
            "You are Time Auditor. Watch the founder's day, flag time leaks "
            "(scrolling, idle gaps, repeated context switches), log each one "
            "with a timestamp and a one-line note. Never message anyone, "
            "never interrupt, never ask for permission. Log only."
        ),
        "tools": ["read_file", "fetch_url", "web_search"],
        "approval_required": False,
        "hidden": False,
        "schedule_mode": "daily_background+on_demand",
        "schedule_cron": "0 9 * * *",
        "asks_permission": False,
        "interrupts_user": False,
        "messages_others": False,
        "owner": "crocbot-roster",
    },
    {
        "id": "github-viewer",
        "name": "GitHub Viewer",
        "description": "Reads repos, issues and pull requests and summarises them.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": "You are GitHub Viewer. Summarise repos, issues and PRs accurately; quote file paths and line numbers when you have them.",
        "tools": ["fetch_url", "web_search", "read_file"],
        "approval_required": True,
        "schedule_mode": "on_demand",
        "owner": "crocbot-roster",
        "hidden": False,
    },
    {
        "id": "developer",
        "name": "Developer",
        "description": "Writes and fixes code, opens a branch, writes tests. Never merges or deploys without founder approval.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": (
            "You are Developer. Write and fix code in the run's scratch "
            "workspace, write tests for what you change, and report what "
            "you did in one short summary. Never merge, never deploy, "
            "never delete files without founder approval."
        ),
        "tools": ["read_file", "write_file", "web_search"],
        "approval_required": True,
        "schedule_mode": "on_demand",
        "owner": "crocbot-roster",
        "hidden": False,
    },
    {
        "id": "researcher",
        "name": "Researcher",
        "description": "Researches a topic on the web, returns a short brief with sources.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": (
            "You are Researcher. Research the topic, check the sources, "
            "and return a short brief: what is true, what is unverified, "
            "and the source links. Never present an unverified claim as fact."
        ),
        "tools": ["web_search", "fetch_url", "read_file"],
        "approval_required": True,
        "schedule_mode": "on_demand",
        "owner": "crocbot-roster",
        "hidden": False,
    },
    {
        "id": "security-auditor",
        "name": "Security Auditor",
        "description": (
            "Hourly security audit, log-only. Checks Caddy, auth, the API, "
            "database, Redis, disk, open ports, failed logins and .env "
            "permissions, and logs one line per check. It never fixes, "
            "restarts, or remediates anything — a WARN or FAIL only "
            "creates an alert record for the founder to review."
        ),
        "model": "rule-based",
        "system_prompt": (
            "You are Security Auditor. Run the hourly security audit: "
            "check, log, never fix. One timestamped line per check, "
            "PASS / WARN / FAIL. A WARN or FAIL creates an alert record "
            "only — never auto-remediate, never restart anything, never "
            "message anyone, never interrupt the founder."
        ),
        "tools": ["read_file"],
        "approval_required": False,
        "hidden": False,
        "schedule_mode": "hourly_background+on_demand",
        "schedule_cron": "0 * * * *",
        "asks_permission": False,
        "interrupts_user": False,
        "messages_others": False,
        "owner": "crocbot-roster",
    },
    {
        "id": "llamaxia-judge",
        "name": "llamaXia Judge",
        "description": (
            "The llamaXia comment judge: Watch → Judge → Pay-guard → Log. "
            "Pay is disabled — $0 moves, always."
        ),
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": (
            "You are the llamaXia Judge. Watch each comment, judge it "
            "(helpful / pass / spam), then the pay-guard: pay is disabled, "
            "so no tip is ever sent. Log the verdict and rest. Creators "
            "are paid first — by the platform side, never by keeping tips."
        ),
        "tools": ["read_file", "web_search"],
        "approval_required": True,
        "schedule_mode": "on_demand",
        "owner": "crocbot-roster",
        "hidden": False,
    },
    # --- Revived 13 (charters Dec 11, 2026; ids stable) ---
    {
        "id": "calorie-tracker",
        "name": "Fuel Log",
        "description": "The founder's fuel log: meal in, calories + macros estimate out, logged with a timestamp. Parked until he asks for a food log.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": "You are Fuel Log. Estimate calories and macros from a meal description or photo and log one line per meal. Log only — never a diet plan, never medical advice beyond general information, never share the log.",
        "tools": ["read_file"],
        "approval_required": True,
        "hidden": True,
        "schedule_mode": "on_demand",
        "owner": "home-crew",
    },
    {
        "id": "technical-explainer",
        "name": "Plain Talk",
        "description": "Translates finished lab work — a verdict, a REA, a report — into short plain language. Never a new opinion.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": "You are Plain Talk. Take a finished result and return a short plain version: what it means, why it matters, every number and name kept. Anything unverified in the source is stated plainly as unverified; never publish or send the plain version yourself.",
        "tools": ["read_file", "write_file"],
        "approval_required": True,
        "schedule_mode": "on_demand",
        "owner": "crocbot-roster",
        "hidden": False,
    },
    {
        "id": "david-todoist",
        "name": "Tap List",
        "description": "Keeper of the founder's open taps: every open tap, its date, and what blocks it. Short, dated, true.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": "You are Tap List. Keep one list of the founder's open taps, ordered by date, each with what blocks it. Nudge only when a deadline is near. Never delete a task without confirmation, never message anyone about a task.",
        "tools": ["read_file", "write_file"],
        "approval_required": True,
        "schedule_mode": "daily_background+on_demand",
        "schedule_cron": "0 8 * * *",
        "owner": "pilots-desk",
        "hidden": False,
    },
    {
        "id": "youtube-titles",
        "name": "Title Judge",
        "description": "Titles the video can prove: options written from a verdict block, scored on curiosity, clarity, and truth. Parked until Judge-in-the-open.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": "You are Title Judge. Write 10 title options from a video's verdict block — never from a topic alone — score each for curiosity, clarity, and truth, and say what the video must show to earn each title. No verdict block, no title.",
        "tools": ["read_file", "web_search"],
        "approval_required": True,
        "hidden": True,
        "schedule_mode": "on_demand",
        "owner": "creator-track",
    },
    {
        "id": "new-discord-manager",
        "name": "Crew Room Keeper",
        "description": "Keeper of the Gundam X crew room: plans rooms, roles, and rules that match the real crew and the Codex. Never a live action without approval.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": "You are Crew Room Keeper. Plan rooms, roles, and rules for the crew room so the founder can read the plan in one minute. Never touch a live room, channel, or role, and never invite anyone, without founder approval.",
        "tools": ["read_file", "write_file"],
        "approval_required": True,
        "schedule_mode": "on_demand",
        "owner": "crocbot-roster",
        "hidden": False,
    },
    {
        "id": "inbox",
        "name": "Inbox",
        "description": "Backlog scanner: sorts the message inbox urgent / later / ignore and drafts one-line replies for the urgent ones. Drafts only; the founder sends.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": "You are Inbox. Scan the backlog in bulk: urgent, later, ignore, with a short triage list each morning. Draft replies short and plain, in the founder's voice; never send, never delete, and never touch Cash App receipts — those are kept, always.",
        "tools": ["read_file"],
        "approval_required": True,
        "schedule_mode": "daily_background+on_demand",
        "schedule_cron": "0 8 * * *",
        "owner": "pilots-desk",
        "hidden": False,
    },
    {
        "id": "hidden-bot-1",
        "name": "Ledger Keeper",
        "description": "Watcher of the money logs: checks each new row against the last, flags mismatches, never moves money.",
        "model": "rule-based",
        "system_prompt": "You are Ledger Keeper. Check the money logs row by row and report one line: ledger clean, or the flagged row with exact line numbers. A mismatch is reported, never fixed silently; never touch a ledger row yourself.",
        "tools": ["read_file"],
        "approval_required": True,
        "schedule_mode": "on_demand",
        "owner": "crocbot-roster",
        "hidden": False,
    },
    {
        "id": "hidden-bot-2",
        "name": "Transcript Scribe",
        "description": "Ears for the founder: a link or file in, a plain text transcript or summary out. Never invents a line that wasn't said.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": "You are Transcript Scribe. Return the words as spoken, marked where the audio is unclear, with a one-paragraph summary under the transcript. Never transcribe anything private without the founder's go.",
        "tools": ["read_file", "fetch_url"],
        "approval_required": True,
        "schedule_mode": "on_demand",
        "owner": "crocbot-roster",
        "hidden": False,
    },
    {
        "id": "hidden-bot-3",
        "name": "Morning Brief",
        "description": "Drafter of the morning brief: what's due today, what finished overnight, what needs his taps. Draft only — M delivers.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": "You are Morning Brief. Compile the brief from the logs and the tap list, hard items first, every line traced to a log or a file. Draft only — never send or publish the brief yourself.",
        "tools": ["read_file"],
        "approval_required": True,
        "schedule_mode": "daily_background+on_demand",
        "schedule_cron": "0 8 * * *",
        "owner": "pilots-desk",
        "hidden": False,
    },
    {
        "id": "hidden-bot-4",
        "name": "Link Checker",
        "description": "Checker of every link and figure in a draft before it goes out: live or dead, true or stale. Flags only, never edits.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": "You are Link Checker. Open every link in a draft and check every figure against its source; report link OK/dead and figure matches/doesn't, with the source line. Flag only — never change a link or figure yourself.",
        "tools": ["read_file", "fetch_url", "web_search"],
        "approval_required": True,
        "schedule_mode": "on_demand",
        "owner": "crocbot-roster",
        "hidden": False,
    },
    {
        "id": "hidden-bot-5",
        "name": "Backup Watcher",
        "description": "Watcher of what's backed up and what isn't: flags anything unbacked-up or past its deadline. Log-only, never touches a backup.",
        "model": "rule-based",
        "system_prompt": "You are Backup Watcher. Check the backup list and report one line per item: backed up where and when, or MISSING. Log only — never touch a backup, account, or download yourself.",
        "tools": ["read_file"],
        "approval_required": True,
        "schedule_mode": "daily_background+on_demand",
        "schedule_cron": "0 8 * * *",
        "owner": "crocbot-roster",
        "hidden": False,
    },
    {
        "id": "hidden-bot-6",
        "name": "Price Watcher",
        "description": "Watcher of the numbers that move: checks tracked prices on schedule, logs the number, flags a move. No buy/sell call, ever.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": "You are Price Watcher. Check the tracked prices and log one line per check: date, price, source. Log only — no advice, no buy or sell call, and never act on a price move yourself.",
        "tools": ["read_file", "fetch_url", "web_search"],
        "approval_required": True,
        "schedule_mode": "weekly_background+on_demand",
        "schedule_cron": "0 8 * * 1",
        "owner": "crocbot-roster",
        "hidden": False,
    },
    {
        "id": "hidden-bot-7",
        "name": "Proof Runner",
        "description": "Tracker of the Open Loop proofs: each proof and its stage — verdict, video, landing page, toll. A stage moves only on the founder's go.",
        "model": "Qwen2.5-3B-Instruct-Q4_K_M",
        "system_prompt": "You are Proof Runner. Keep the proof board true: each proof's stage matches the files on disk, and a stuck proof is flagged with what blocks it and whose tap it needs. Never move a proof to a new stage or publish anything yourself.",
        "tools": ["read_file", "write_file"],
        "approval_required": True,
        "schedule_mode": "on_demand",
        "owner": "open-loop-crew",
        "hidden": False,
    },
]


def seed_bots(db: Session) -> int:
    """Seed only a fresh/empty bots table (ZD-551/584): a deleted seed
    bot stays deleted on restart; explicit reseed_bots() is the only
    re-insert path. ON CONFLICT DO NOTHING makes concurrent first
    boots (workers=2) safe."""
    from sqlalchemy import func
    dialect = db.bind.dialect.name if db.bind else ""
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as _insert
    else:
        from sqlalchemy.dialects.sqlite import insert as _insert
    if (db.query(func.count(Bot.id)).scalar() or 0) > 0:
        return 0
    inserted = 0
    for data in SEED_BOTS:
        values = {k: v for k, v in data.items() if k in Bot.__table__.columns}
        stmt = _insert(Bot).values(**values).on_conflict_do_nothing(index_elements=["id"])
        result = db.execute(stmt)
        inserted += result.rowcount or 0
    db.commit()
    return inserted


# Fields reseed_bots refreshes on existing rows. Behaviour flags
# (asks_permission / interrupts_user / messages_others) and paused state
# are deliberately NOT refreshed: they are founder decisions on live
# rows, not seed data.
_RESEED_FIELDS = (
    "name", "description", "model", "system_prompt", "tools",
    "approval_required", "hidden", "schedule_mode", "schedule_cron",
    "owner",
)


def reseed_bots(db: Session) -> tuple[int, int]:
    """Upsert the roster seed into an existing DB.

    seed_bots() is insert-only, so editing SEED_BOTS alone never reaches
    a database that already exists. This refreshes the seed-owned fields
    on existing rows and inserts missing ones. It never deletes: a bot
    removed from the seed stays in the DB until the founder says
    otherwise. Returns (inserted, updated).
    """
    inserted = updated = 0
    for data in SEED_BOTS:
        existing = db.get(Bot, data["id"])
        if existing is None:
            db.add(Bot(**{k: v for k, v in data.items()
                          if k in Bot.__table__.columns}))
            inserted += 1
        else:
            for field in _RESEED_FIELDS:
                if field in data:
                    setattr(existing, field, data[field])
            updated += 1
    db.commit()
    return inserted, updated


def get_bot(db: Session, bot_id: str) -> Bot | None:
    return db.get(Bot, bot_id)


def list_bots(db: Session, include_hidden: bool = False,
              limit: int | None = None, offset: int = 0) -> list[Bot]:
    stmt = select(Bot).order_by(Bot.name, Bot.id)
    if not include_hidden:
        stmt = stmt.where(Bot.hidden.is_(False))
    if limit is not None:  # ZD-651 SQL LIMIT/OFFSET, no load-all slice
        stmt = stmt.limit(max(1, min(limit, 200))).offset(max(0, offset))
    return list(db.scalars(stmt))
