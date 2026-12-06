"""Security Auditor — hourly, read-only security checks, log-only.

Claude Code-style: the auditor checks, it never fixes. Every run is
read-only against the local stack, writes one timestamped line per
check to the bot's plain-file memory, and creates an alert record for
any WARN / FAIL. Nothing here auto-remediates, nothing sends anything
outward, nothing touches the live server — the VPS wiring (a worker
container on an hourly schedule) is a deploy step, not this module.

Checks (all read-only):
- ``caddy_up`` — unauthenticated GET on the public /health must be
  refused with 401 (Caddy basic_auth in front). A 200 means the API
  is public; unreachable means Caddy is down.
- ``caddy_auth`` — GET with the configured credentials must return
  200. Skipped when no auth password is configured for the audit.
- ``api_health`` — local /health returns 200.
- ``database`` — SELECT 1 succeeds (Postgres on the VPS, SQLite in dev).
- ``redis`` — TCP reachable when a REDIS_URL is configured.
- ``worker_time_auditor`` — the Time Auditor bot is not paused and
  its last run did not fail.
- ``disk`` — warn at 80%, fail at 90% (same thresholds as §8).
- ``open_ports`` — only 22/80/443 may listen; anything else fails.
- ``failed_auth_attempts`` — count of 401 lines in the Caddy log
  file, when one is configured; warn >25, fail >100.
- ``env_permissions`` — the server .env file must be mode 600.

Every check also runs in-process here with no network when the
caller injects stub dependencies — that is how the tests drive it.
Secrets (the auth password) are never logged.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import socket
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import settings
from .db import Bot, Run
from .memory import append_memory_note, memory_dir
from .observability import create_alert, disk_stats, get_logger, log_event

logger = get_logger("crocbot.security_audit")

BOT_ID = "security-auditor"
# Routine: hourly, on the hour. The worker container runs this on the
# VPS (see docker-compose.yml worker-security-auditor); locally the
# same run is `python -m app.agent.worker --bot security-auditor --once`.
SCHEDULE_CRON = "0 * * * *"
SCHEDULE_INTERVAL_S = 3600

EXPECTED_PORTS = {22, 80, 443}
FAILED_AUTH_WARN = 25
FAILED_AUTH_FAIL = 100

REPO_ROOT = Path(__file__).resolve().parents[2]
LATEST_FILE = "security-audit-latest.json"

# Statuses: pass | warn | fail | skip. "skip" means the check could
# not run here (no public URL, no log file, no .env) — honest, not a
# fake pass.
STATUSES = ("pass", "warn", "fail", "skip")


def _utc_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _public_base_url() -> str | None:
    """Public entry point, if one is configured.

    CROCBOT_PUBLIC_URL wins; otherwise CROCBOT_DOMAIN (the Caddyfile
    serves http:// on an IP, TLS on a real domain). The .env.example
    placeholder is not a real domain.
    """
    url = os.environ.get("CROCBOT_PUBLIC_URL", "").strip()
    if url:
        return url.rstrip("/")
    domain = os.environ.get("CROCBOT_DOMAIN", "").strip()
    if domain and domain != "chat.example.com":
        return f"http://{domain}"
    return None


def _default_http_get(url: str, auth: tuple[str, str] | None = None,
                      timeout: float = 5.0) -> int | None:
    """GET a URL, return the status code, or None when unreachable.

    Only the status code is returned — never a body, never a secret.
    """
    import httpx

    try:
        resp = httpx.get(url, auth=auth, timeout=timeout, follow_redirects=False)
        return resp.status_code
    except Exception:
        return None


def _default_redis_ping() -> bool | None:
    """True when the configured Redis answers, False when it does not,
    None when no Redis is configured (local dev)."""
    url = settings.redis_url.strip()
    if not url:
        return None
    # redis://[:password@]host:port/db — auth is not needed to prove
    # reachability: a -NOAUTH reply still proves the server is there.
    m = re.match(r"redis://(?:[^@]*@)?([^:/]+):(\d+)", url)
    if not m:
        return None
    host, port = m.group(1), int(m.group(2))
    try:
        with socket.create_connection((host, port), timeout=2.0) as sock:
            sock.sendall(b"PING\r\n")
            sock.settimeout(2.0)
            reply = sock.recv(64)
            return bool(reply.startswith((b"+", b"-")))
    except OSError:
        return False


def _listening_ports() -> list[int] | None:
    """Listening TCP ports from /proc/net/tcp{,6} (Linux only).

    Returns None when the table cannot be read — the check then
    skips honestly instead of reporting a fake pass.
    """
    ports: set[int] = set()
    read_any = False
    for name in ("tcp", "tcp6"):
        try:
            lines = (Path("/proc/net") / name).read_text(encoding="utf-8").splitlines()[1:]
        except OSError:
            continue
        read_any = True
        for line in lines:
            parts = line.split()
            if len(parts) < 4 or parts[3] != "0A":  # 0A = LISTEN
                continue
            try:
                ports.add(int(parts[1].rsplit(":", 1)[1], 16))
            except ValueError:
                continue
    return sorted(ports) if read_any else None


def _count_failed_auth(log_path: Path | None) -> int | None:
    """Count 401 lines in the Caddy log file, or None when there is
    no log file configured / readable."""
    if log_path is None:
        return None
    try:
        text_body = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return sum(1 for line in text_body.splitlines() if " 401 " in line)


def _env_mode(env_path: Path) -> int | None:
    """File mode of the server .env, or None when there is no .env."""
    try:
        return env_path.stat().st_mode & 0o777
    except OSError:
        return None


@dataclass
class AuditDeps:
    """Injectable dependencies — the real ones by default, stubs in tests."""
    public_base_url: str | None = field(default_factory=_public_base_url)
    api_base_url: str = field(
        default_factory=lambda: os.environ.get(
            "CROCBOT_API_URL", f"http://{settings.host}:{settings.port}"))
    auth_user: str = field(default_factory=lambda: os.environ.get("CROCBOT_USER", "crocbot"))
    auth_password: str = field(default_factory=lambda: os.environ.get("CROCBOT_AUTH_PASSWORD", ""))
    http_get: Callable[..., int | None] = _default_http_get
    redis_ping: Callable[[], bool | None] = _default_redis_ping
    listening_ports: Callable[[], list[int] | None] = _listening_ports
    caddy_log_path: Path | None = field(
        default_factory=lambda: (
            Path(os.environ["CROCBOT_CADDY_LOG_PATH"])
            if os.environ.get("CROCBOT_CADDY_LOG_PATH") else None
        ))
    env_path: Path = field(default_factory=lambda: REPO_ROOT / ".env")


def _check(name: str, status: str, detail: str) -> dict:
    assert status in STATUSES, status
    return {"name": name, "status": status, "detail": detail}


def run_audit(db: Session | None = None, deps: AuditDeps | None = None) -> dict:
    """Run every check, read-only. Returns the full result dict.

    No check here writes, fixes, restarts, or sends anything — the
    caller (log_audit) only records the outcome.
    """
    deps = deps or AuditDeps()
    started = _utc_iso()
    checks: list[dict] = []

    # --- Caddy: the public gate --------------------------------------
    if deps.public_base_url is None:
        checks.append(_check("caddy_up", "skip",
                             "no public URL configured (local dev, no Caddy in front)"))
        checks.append(_check("caddy_auth", "skip",
                             "no public URL configured (local dev, no Caddy in front)"))
    else:
        unauth = deps.http_get(f"{deps.public_base_url}/health")
        if unauth is None:
            checks.append(_check("caddy_up", "fail",
                                 f"Caddy unreachable at {deps.public_base_url}"))
        elif unauth == 401:
            checks.append(_check("caddy_up", "pass",
                                 "unauthenticated /health refused with 401"))
        elif unauth == 200:
            checks.append(_check("caddy_up", "fail",
                                 "public /health answers 200 without auth — "
                                 "Caddy basic_auth is not in front"))
        else:
            checks.append(_check("caddy_up", "fail",
                                 f"unexpected status {unauth} on unauthenticated /health"))
        if not deps.auth_password:
            checks.append(_check("caddy_auth", "skip",
                                 "no auth password configured for the audit "
                                 "(set CROCBOT_AUTH_PASSWORD on the VPS to enable)"))
        else:
            authed = deps.http_get(
                f"{deps.public_base_url}/health",
                auth=(deps.auth_user, deps.auth_password))
            if authed is None:
                checks.append(_check("caddy_auth", "fail",
                                     f"Caddy unreachable at {deps.public_base_url}"))
            elif authed == 200:
                checks.append(_check("caddy_auth", "pass",
                                     "authenticated /health returns 200"))
            elif authed == 401:
                checks.append(_check("caddy_auth", "fail",
                                     "configured credentials rejected (401)"))
            else:
                checks.append(_check("caddy_auth", "fail",
                                     f"unexpected status {authed} on authenticated /health"))

    # --- Local API ----------------------------------------------------
    api = deps.http_get(f"{deps.api_base_url}/health")
    if api == 200:
        checks.append(_check("api_health", "pass", "local /health returns 200"))
    elif api is None:
        checks.append(_check("api_health", "fail",
                             f"local API unreachable at {deps.api_base_url}"))
    else:
        checks.append(_check("api_health", "fail",
                             f"local /health returned {api}"))

    # --- Database -----------------------------------------------------
    if db is None:
        checks.append(_check("database", "skip", "no DB session given to the audit"))
    else:
        try:
            db.execute(text("SELECT 1"))
            scheme = settings.database_url.split("://", 1)[0]
            checks.append(_check("database", "pass", f"SELECT 1 ok ({scheme})"))
        except Exception as exc:
            checks.append(_check("database", "fail", f"SELECT 1 failed: {exc}"))

    # --- Redis --------------------------------------------------------
    redis = deps.redis_ping()
    if redis is None:
        checks.append(_check("redis", "skip", "no REDIS_URL configured (local dev)"))
    elif redis:
        checks.append(_check("redis", "pass", "Redis answers PING"))
    else:
        checks.append(_check("redis", "fail", "Redis configured but unreachable"))

    # --- Time Auditor worker ------------------------------------------
    if db is None:
        checks.append(_check("worker_time_auditor", "skip", "no DB session given to the audit"))
    else:
        bot = db.get(Bot, "time-auditor")
        if bot is None:
            checks.append(_check("worker_time_auditor", "warn",
                                 "time-auditor bot not in the roster"))
        elif bot.paused:
            checks.append(_check("worker_time_auditor", "warn",
                                 f"time-auditor paused: {bot.paused_reason or 'no reason'}"))
        else:
            last = (db.query(Run).filter(Run.bot_id == "time-auditor")
                    .order_by(Run.created_at.desc()).first())
            if last is None:
                checks.append(_check("worker_time_auditor", "warn",
                                     "time-auditor has no runs recorded yet"))
            elif last.status == "failed":
                checks.append(_check("worker_time_auditor", "fail",
                                     f"time-auditor last run failed ({last.id})"))
            else:
                checks.append(_check("worker_time_auditor", "pass",
                                     f"time-auditor last run {last.status}"))

    # --- Disk ---------------------------------------------------------
    # A missing/unreadable data dir must not crash the audit — it is
    # itself a failure to report.
    try:
        disk = disk_stats()
    except OSError as exc:
        checks.append(_check("disk", "fail", f"disk usage unreadable: {exc}"))
        disk = None
    if disk is not None:
        if disk["level"] == "ok":
            checks.append(_check("disk", "pass",
                                 f"disk {disk['used_pct']}% used ({disk['used_gb']}/{disk['total_gb']} GB)"))
        elif disk["level"] == "warn":
            checks.append(_check("disk", "warn",
                                 f"disk {disk['used_pct']}% used — over the 80% warn line"))
        else:
            checks.append(_check("disk", "fail",
                                 f"disk {disk['used_pct']}% used — over the 90% critical line"))

    # --- Open ports ---------------------------------------------------
    ports = deps.listening_ports()
    if ports is None:
        checks.append(_check("open_ports", "skip",
                             "listening ports not readable on this host"))
    else:
        extra = sorted(set(ports) - EXPECTED_PORTS)
        if not extra:
            checks.append(_check("open_ports", "pass",
                                 f"listening ports {ports} — only expected ports"))
        else:
            checks.append(_check("open_ports", "fail",
                                 f"unexpected listening ports: {extra} (listening: {ports})"))

    # --- Failed auth attempts -----------------------------------------
    failed = _count_failed_auth(deps.caddy_log_path)
    if failed is None:
        checks.append(_check("failed_auth_attempts", "skip",
                             "no Caddy log file configured (set CROCBOT_CADDY_LOG_PATH)"))
    elif failed > FAILED_AUTH_FAIL:
        checks.append(_check("failed_auth_attempts", "fail",
                             f"{failed} failed auth (401) lines in the Caddy log"))
    elif failed > FAILED_AUTH_WARN:
        checks.append(_check("failed_auth_attempts", "warn",
                             f"{failed} failed auth (401) lines in the Caddy log"))
    else:
        checks.append(_check("failed_auth_attempts", "pass",
                             f"{failed} failed auth (401) lines in the Caddy log"))

    # --- .env permissions ----------------------------------------------
    mode = _env_mode(deps.env_path)
    if mode is None:
        checks.append(_check("env_permissions", "skip",
                             "no .env file (local dev)"))
    elif mode == 0o600:
        checks.append(_check("env_permissions", "pass", ".env is mode 600"))
    else:
        checks.append(_check("env_permissions", "fail",
                             f".env is mode {mode:03o} — must be 600"))

    counts = {s: sum(1 for c in checks if c["status"] == s) for s in STATUSES}
    overall = "fail" if counts["fail"] else "warn" if counts["warn"] else "pass"
    return {
        "bot_id": BOT_ID,
        "started_at": started,
        "finished_at": _utc_iso(),
        "overall": overall,
        "counts": counts,
        "checks": checks,
    }


def latest_path() -> Path:
    path = memory_dir().parent / LATEST_FILE
    return path


def load_latest() -> dict | None:
    """Last audit result, or None when no audit has run yet."""
    path = latest_path()
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def log_audit(result: dict, db: Session | None = None) -> dict:
    """Record an audit: one memory line per check, latest JSON on
    disk, a structured log event, and an alert record per WARN/FAIL.

    Recording only — this never fixes, restarts, or remediates
    anything. The founder reviews the log and decides.
    """
    stamp = result["finished_at"]
    for check in result["checks"]:
        line = (f"audit {stamp} {check['name']}={check['status']}: "
                f"{check['detail']}")
        # One line per check, no newlines, no secrets (details never
        # carry credentials — see run_audit).
        line = " ".join(line.splitlines()).strip()
        try:
            append_memory_note(BOT_ID, line, kind="note")
        except Exception:
            pass  # Memory is a log, not a gate.
    try:
        latest_path().write_text(json.dumps(result, indent=2), encoding="utf-8")
    except OSError:
        pass
    log_event(logger, "info" if result["overall"] == "pass" else "warning",
              "security audit finished", bot_id=BOT_ID,
              overall=result["overall"], counts=result["counts"])
    if db is not None:
        for check in result["checks"]:
            if check["status"] == "fail":
                create_alert(db, kind="security_audit", bot_id=BOT_ID,
                             severity="critical",
                             message=f"Security audit FAIL: {check['name']}: {check['detail']}")
            elif check["status"] == "warn":
                create_alert(db, kind="security_audit", bot_id=BOT_ID,
                             severity="warn",
                             message=f"Security audit WARN: {check['name']}: {check['detail']}")
    return result


def run_and_log(db: Session | None = None, deps: AuditDeps | None = None) -> dict:
    """One full audit run: check, then record. Returns the result."""
    return log_audit(run_audit(db=db, deps=deps), db=db)


if __name__ == "__main__":
    # Read-only CLI: python -m app.security_audit [--once]
    import argparse

    from .db import SessionLocal, init_db, seed_bots

    parser = argparse.ArgumentParser(prog="crocbot-security-audit")
    parser.add_argument("--once", action="store_true", help="run one audit and exit")
    args = parser.parse_args()
    init_db()
    session = SessionLocal()
    try:
        seed_bots(session)
        result = run_and_log(db=session)
    finally:
        session.close()
    print(json.dumps(result, indent=2))
