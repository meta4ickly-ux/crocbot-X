# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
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
- ``kernel_version`` — the running kernel is at/above the fixed
  version for its series (Fragnesia CVE-2026-46300 and the Sept 2026
  local-root bugs); an unknown series warns, an unreadable version
  skips. Read-only: uname only, never a patch, reboot, or install.

Host vs container (L-16): two checks assume the host, and inside a
worker container they see the container instead — ``open_ports``
reads ``/proc/net/tcp`` (the container's namespace, not the host's)
and ``env_permissions`` reads ``REPO_ROOT/.env`` (not present in the
container). Run the auditor on the host, or mount the host's
``/proc`` read-only at ``/host/proc`` and set
``CROCBOT_PROC_DIR=/host/proc``, and bind-mount the server ``.env``
read-only at ``/app/.env`` (see docker-compose.yml
worker-security-auditor). The public-URL probe uses ``https://``
when the domain is real (C-1 TLS); ``CROCBOT_PUBLIC_URL`` wins when
set, and may be ``http://`` only for a local/plain-IP entry point.

CVE tagging (Dec 6, 2026): a WARN/FAIL finding can carry ``cve_ids`` —
the known CVEs in the same failure class as the finding, so the
founder sees *which* named vulnerability the open door belongs to.
A tag is context, NOT a diagnosis: the auditor cannot tell whether
a CVE is present, and it never claims one is — it only says this
finding opens the same door the CVE walks through. Every entry in
``CVE_REFERENCE`` was verified against a public record (vendor
advisory, cve.org, or a distro security notice); anything that
could not be verified was left out. A finding with no match gets
an empty list — a CVE is never invented.

Every check also runs in-process here with no network when the
caller injects stub dependencies — that is how the tests drive it.
Secrets (the auth password) are never logged.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import tempfile
import threading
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


@dataclass(frozen=True)
class CveEntry:
    """One verified CVE tied to a check failure class.

    cve_id: the CVE identifier, verified against a public record.
    title: one-line description of the vulnerability.
    check: the audit check this CVE is relevant to.
    match: regex searched in the finding detail ("" = any warn/fail
        of that check). Word boundaries keep port 8000 from matching
        18000, and so on.
    why: why this CVE is tagged on this finding — the risk the
        finding opens, in plain words.
    source: where the CVE was verified, with the fix version.
    """
    cve_id: str
    title: str
    check: str
    match: str
    why: str
    source: str


# Known-CVE reference, Dec 6, 2026. Small on purpose: only CVEs
# verified against a public record, and only where an auditor
# finding genuinely opens the same door. Everything else — a
# brute-force storm, loose .env permissions, a down database, a
# full disk — has no CVE to tag, and stays untagged rather than
# guessed. Deliberately NOT mapped: Postgres (CVE-2025-1094 is a
# client-side psql issue, not an exposure finding), SQLite, UFW and
# fail2ban (no auditor check reads them), and CVE-2025-16892
# (Postgres RCE claim from a single weak source, unverifiable —
# left out, not recorded as fact).
#
# Kernel reference (Dec 6, 2026): the ``kernel_version`` check
# compares the running kernel against EACH CVE's fixed version for
# its series, so a kernel fixed for one flaw but open to another is
# tagged only with the flaws it is actually open to — a fixed CVE
# is never tagged. A series with no known fixed version, or an
# Ubuntu build whose fixed package is not in the reference, warns
# with empty cve_ids: unknown is reported, never invented. Ubuntu
# kernels carry backported fixes, so their patch number says
# nothing — they are compared by Ubuntu ABI number against the
# known fixed package instead. The detail line always names what
# was verified, so a pass never claims more than the reference
# covers (e.g. the Sept 2026 fixes are not listed for the 7.0/7.1
# series, and the check says so).
CVE_REFERENCE: tuple[CveEntry, ...] = (
    CveEntry(
        cve_id="CVE-2025-49844",
        title="Redis Lua use-after-free may lead to remote code execution (RediShell)",
        check="open_ports",
        match=r"\b6379\b",
        why=("an exposed Redis port is the precondition: default Redis "
             "runs with no auth, and this flaw lets any authenticated "
             "user run code as the Redis process"),
        source=("redis.io security advisory CVE-2025-49844; "
                "GHSA-4789-qfc9-5f9q; CVSS 10.0; fixed in Redis 8.2.2 / "
                "8.0.4 / 7.4.6 / 7.2.11"),
    ),
    CveEntry(
        cve_id="CVE-2025-32023",
        title="Redis HyperLogLog out-of-bounds write may lead to remote code execution",
        check="open_ports",
        match=r"\b6379\b",
        why=("same exposure as CVE-2025-49844: a reachable Redis is "
             "the door, and this flaw is another way through it"),
        source=("cve.org CVE-2025-32023; CVSS 7.0-8.8; fixed in Redis "
                "8.0.3 / 7.4.5 / 7.2.10 / 6.2.19"),
    ),
    CveEntry(
        cve_id="CVE-2024-47874",
        title="Starlette multipart/form-data denial of service (unbounded buffering)",
        check="open_ports",
        match=r"\b8000\b",
        why=("an exposed uvicorn/FastAPI dev server is directly "
             "reachable for an unauthenticated multipart DoS, even "
             "behind a reverse proxy"),
        source=("GHSA-f96h-pmfr-66vw; CVSS 7.5 (3.1) / 8.7 (4.0); "
                "fixed in starlette 0.40.0; affects all FastAPI apps "
                "accepting form requests"),
    ),
    CveEntry(
        cve_id="CVE-2026-27585",
        title="Caddy file matcher does not sanitize backslashes, bypassing path-based security restrictions",
        check="caddy_up",
        match=r"200 without auth",
        why=("the gate is not enforcing auth on a protected path; "
             "this is the known Caddy bypass class for path-based "
             "access controls — same door, not a diagnosis"),
        source="Ubuntu USN-9260-1 (2026-11-30)",
    ),
    CveEntry(
        cve_id="CVE-2026-27587",
        title="Caddy HTTP path matcher case-sensitive with percent-escapes, bypassing path-based routing and access controls",
        check="caddy_up",
        match=r"200 without auth",
        why=("same as CVE-2026-27585: the gate is not enforcing auth "
             "on a protected path"),
        source="Ubuntu USN-9260-1 (2026-11-30)",
    ),
    CveEntry(
        cve_id="CVE-2026-27588",
        title="Caddy HTTP host matcher case-sensitive with large host lists, bypassing host-based routing and access controls",
        check="caddy_up",
        match=r"200 without auth",
        why=("same as CVE-2026-27585: the gate is not enforcing auth "
             "on a protected path"),
        source="Ubuntu USN-9260-1 (2026-11-30)",
    ),
)


def cve_ids_for(check: dict) -> list[str]:
    """CVE IDs related to a WARN/FAIL finding, or [] when none match.

    Context, not a diagnosis: a tag names a verified CVE in the same
    failure class as the finding. Pass/skip findings never carry
    tags, and a finding with no matching entry gets an empty list —
    a CVE is never invented.
    """
    if check["status"] not in ("warn", "fail"):
        return []
    detail = check["detail"]
    return [entry.cve_id for entry in CVE_REFERENCE
            if entry.check == check["name"]
            and (not entry.match or re.search(entry.match, detail))]


# --- Kernel version reference (Dec 6, 2026) -------------------------
# Fragnesia (CVE-2026-46300): Linux kernel local privilege
# escalation via IPsec ESP-in-TCP, disclosed May 13, 2026, actively
# exploited chained with PHP2Shell (CVE-2026-109618/109619), CISA
# KEV Oct 28, 2026. Fixed upstream in 5.10.257, 5.15.208, 6.1.174,
# 6.6.141, 6.12.91, 6.18.33, 7.0.10, 7.1.
# September 2026 local-root bugs — DirtyAH6 (CVE-2026-80844),
# TUNderflow (CVE-2026-81000), PPPoEject (CVE-2026-68121),
# DiagSpill (CVE-2026-74469) — fixed in 5.10.270, 5.15.221, 6.1.188,
# 6.6.157, 6.12.109, 6.18.50, 7.2.4.
FRAGNESIA_CVE = "CVE-2026-46300"
FRAGNESIA_FIXED: dict[tuple[int, int], tuple[int, int, int]] = {
    (5, 10): (5, 10, 257),
    (5, 15): (5, 15, 208),
    (6, 1): (6, 1, 174),
    (6, 6): (6, 6, 141),
    (6, 12): (6, 12, 91),
    (6, 18): (6, 18, 33),
    (7, 0): (7, 0, 10),
    (7, 1): (7, 1, 0),  # fixed in the 7.1 release itself
    (7, 2): (7, 2, 0),  # any 7.2 contains the 7.1 fix
}
SEPT_CVES = ("CVE-2026-80844", "CVE-2026-81000",
             "CVE-2026-68121", "CVE-2026-74469")
SEPT_FIXED: dict[tuple[int, int], tuple[int, int, int]] = {
    (5, 10): (5, 10, 270),
    (5, 15): (5, 15, 221),
    (6, 1): (6, 1, 188),
    (6, 6): (6, 6, 157),
    (6, 12): (6, 12, 109),
    (6, 18): (6, 18, 50),
    (7, 2): (7, 2, 4),
}
# Ubuntu fixed packages, keyed by (major, minor, patch) base:
# value is (fixed ABI number, full fixed package version).
# Ubuntu 24.04: linux 6.8.0-124.124; Ubuntu 22.04: 5.15.0-181.191.
# These packages are cited for the Fragnesia fix.
UBUNTU_FIXED: dict[tuple[int, int, int], tuple[int, str]] = {
    (6, 8, 0): (124, "6.8.0-124.124"),
    (5, 15, 0): (181, "5.15.0-181.191"),
}
UBUNTU_FLAVORS = ("generic", "lowlatency", "aws", "azure", "gcp",
                  "oracle", "raspi", "oem", "hwe", "virtual", "kvm")


def _fmt_version(v: tuple[int, int, int]) -> str:
    return ".".join(str(n) for n in v)


def evaluate_kernel_release(release: str | None) -> tuple[str, str, list[str]]:
    """Judge one kernel release string. Returns (status, detail, cve_ids).

    Read-only and pure — no system calls, no installs, no reboots.
    cve_ids holds only the CVEs the running kernel is actually
    below the fix for; unknown series warn with an empty list.
    """
    if not release:
        return ("skip", "kernel release unreadable on this host", [])

    ubuntu = re.match(
        r"^(\d+)\.(\d+)\.(\d+)-(\d+)-(?:"
        + "|".join(UBUNTU_FLAVORS) + r")$", release)
    if ubuntu:
        base = tuple(int(ubuntu.group(i)) for i in (1, 2, 3))
        abi = int(ubuntu.group(4))
        fixed = UBUNTU_FIXED.get(base)
        if fixed is None:
            return ("warn",
                    f"Ubuntu kernel {release} — no known fixed package "
                    "in the reference, could not verify",
                    [])
        fixed_abi, pkg = fixed
        if abi >= fixed_abi:
            return ("pass",
                    f"Ubuntu kernel {release} is at/above the fixed "
                    f"package linux {pkg} (Fragnesia {FRAGNESIA_CVE})",
                    [])
        return ("fail",
                f"Ubuntu kernel {release} is below the fixed package "
                f"linux {pkg} — Fragnesia ({FRAGNESIA_CVE}) is not "
                "fixed in this build",
                [FRAGNESIA_CVE])

    m = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?", release)
    if not m:
        return ("warn",
                f"could not parse kernel release {release!r} — "
                "could not verify",
                [])
    running = (int(m.group(1)), int(m.group(2)),
               int(m.group(3)) if m.group(3) is not None else 0)
    series = running[:2]
    frag = FRAGNESIA_FIXED.get(series)
    sept = SEPT_FIXED.get(series)
    if frag is None and sept is None:
        return ("warn",
                f"kernel series {series[0]}.{series[1]} has no known "
                "fixed version in the reference — could not verify",
                [])
    open_items: list[str] = []
    verified: list[str] = []
    if frag is not None:
        if running < frag:
            open_items.append(
                f"{FRAGNESIA_CVE} (Fragnesia) fixed in {_fmt_version(frag)}")
        else:
            verified.append(
                f"{FRAGNESIA_CVE} (Fragnesia) fixed in {_fmt_version(frag)}")
    if sept is not None:
        if running < sept:
            open_items.append(
                "Sept 2026 local-root bugs " + ", ".join(SEPT_CVES) +
                f" fixed in {_fmt_version(sept)}")
        else:
            verified.append(
                "Sept 2026 local-root bugs fixed in " + _fmt_version(sept))
    if open_items:
        cve_ids = ([FRAGNESIA_CVE]
                   if frag is not None and running < frag else [])
        if sept is not None and running < sept:
            cve_ids.extend(SEPT_CVES)
        return ("fail",
                f"kernel {release} is below the fixed version(s): "
                + "; ".join(open_items),
                cve_ids)
    detail = (f"kernel {release} is at/above the fixed version(s) for "
              f"the {series[0]}.{series[1]} series — " + "; ".join(verified))
    if frag is None or sept is None:
        missing = ("Sept 2026 local-root fixes" if sept is None
                   else "Fragnesia fix")
        detail += (f"; the {missing} are not listed for the "
                   f"{series[0]}.{series[1]} series, so they are not "
                   "verified here")
    return ("pass", detail, [])


def _default_kernel_release() -> str | None:
    """Running kernel release (uname -r), or None when unreadable."""
    try:
        import platform

        return platform.uname().release or None
    except Exception:
        return None

# Statuses: pass | warn | fail | skip. "skip" means the check could
# not run here (no public URL, no log file, no .env) — honest, not a
# fake pass.
STATUSES = ("pass", "warn", "fail", "skip")


def _utc_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _public_base_url() -> str | None:
    """Public entry point, if one is configured.

    CROCBOT_PUBLIC_URL wins; otherwise CROCBOT_DOMAIN. A real domain
    is probed over https:// (C-1 TLS); the .env.example placeholder
    is not a real domain.
    """
    url = os.environ.get("CROCBOT_PUBLIC_URL", "").strip()
    if url:
        # ZD-288: basic-auth password only ever to https (or loopback).
        import urllib.parse as _up
        parsed = _up.urlparse(url)
        if parsed.scheme != "https" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
            return None
        if parsed.username or parsed.password:
            return None
        return url.rstrip("/")
    domain = os.environ.get("CROCBOT_DOMAIN", "").strip().lower()
    if domain and domain != "chat.example.com" and re.fullmatch(r"[a-z0-9.-]+", domain):
        return f"https://{domain}"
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
    skips honestly instead of reporting a fake pass. CROCBOT_PROC_DIR
    overrides the /proc root (L-16): set it to /host/proc when the
    host's /proc is mounted read-only into the auditor container,
    so the check sees the host's ports, not the container's.
    """
    proc_dir = Path(os.environ.get("CROCBOT_PROC_DIR", "/proc"))
    ports: set[int] = set()
    read_any = False
    for name in ("tcp", "tcp6"):
        try:
            lines = (proc_dir / "net" / name).read_text(encoding="utf-8").splitlines()[1:]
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
    kernel_release: Callable[[], str | None] = _default_kernel_release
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

    # --- Kernel version ---------------------------------------------
    # Read-only: uname only. Never patches, reboots, or installs.
    kstatus, kdetail, kcves = evaluate_kernel_release(deps.kernel_release())
    kernel_check = _check("kernel_version", kstatus, kdetail)
    kernel_check["cve_ids"] = kcves
    checks.append(kernel_check)

    # CVE context: every check carries cve_ids (empty when no known
    # CVE matches the finding — never invented). The kernel check
    # sets its own cve_ids from its per-CVE version comparison, so
    # it is left alone here.
    for check in checks:
        if "cve_ids" not in check:
            check["cve_ids"] = cve_ids_for(check)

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


_LATEST_LOCK = threading.Lock()


def _audit_stamp(result: dict | None) -> tuple[dt.datetime, dt.datetime] | None:
    """(finished_at, started_at) sort key, or None if unparseable."""
    if not isinstance(result, dict):
        return None
    try:
        finished = dt.datetime.fromisoformat(str(result["finished_at"]))
        started = dt.datetime.fromisoformat(str(result.get("started_at") or result["finished_at"]))
    except (KeyError, TypeError, ValueError):
        return None
    if finished.tzinfo is None:
        finished = finished.replace(tzinfo=dt.timezone.utc)
    if started.tzinfo is None:
        started = started.replace(tzinfo=dt.timezone.utc)
    return (finished, started)


def _write_latest_if_newer(result: dict) -> bool:
    """Atomically replace latest JSON only if ``result`` is newer.

    ZD-950: a slow/stale audit finishing late must not overwrite a
    newer result (stale PASS masking a newer FAIL). Serialized with a
    thread lock + flock (workers=2 / separate CLI), compared against
    load_latest() under the lock, written via temp file + os.replace
    so readers never see a torn file. Equal or unparseable incoming
    stamps keep the existing latest (fail closed).
    """
    path = latest_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LATEST_LOCK:
        with open(path.with_suffix(".lock"), "a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh, fcntl.LOCK_EX)
            existing = load_latest()
            incoming_stamp = _audit_stamp(result)
            existing_stamp = _audit_stamp(existing)
            if existing is not None and (
                incoming_stamp is None
                or (existing_stamp is not None and existing_stamp >= incoming_stamp)
            ):
                return False
            fd, tmp_name = tempfile.mkstemp(
                dir=str(path.parent), prefix=path.name + ".", suffix=".tmp"
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(json.dumps(result, indent=2))
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_name, path)
            except BaseException:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
            return True


def log_audit(result: dict, db: Session | None = None) -> dict:
    """Record an audit: one memory line per check, latest JSON on
    disk, a structured log event, and an alert record per WARN/FAIL.

    Recording only — this never fixes, restarts, or remediates
    anything. The founder reviews the log and decides.
    """
    stamp = result["finished_at"]
    for check in result["checks"]:
        cve_suffix = ""
        if check.get("cve_ids"):
            cve_suffix = " [cve: " + ", ".join(check["cve_ids"]) + "]"
        line = (f"audit {stamp} {check['name']}={check['status']}: "
                f"{check['detail']}{cve_suffix}")
        # One line per check, no newlines, no secrets (details never
        # carry credentials — see run_audit).
        line = " ".join(line.splitlines()).strip()
        try:
            append_memory_note(BOT_ID, line, kind="note")
        except Exception:
            pass  # Memory is a log, not a gate.
    try:
        _write_latest_if_newer(result)
    except OSError:
        pass
    log_event(logger, "info" if result["overall"] == "pass" else "warning",
              "security audit finished", bot_id=BOT_ID,
              overall=result["overall"], counts=result["counts"])
    if db is not None:
        for check in result["checks"]:
            # The alerts table has no CVE column, so the IDs ride in
            # the message itself — the alert row carries them verbatim.
            cve_suffix = ""
            if check.get("cve_ids"):
                cve_suffix = " [CVE: " + ", ".join(check["cve_ids"]) + "]"
            if check["status"] == "fail":
                create_alert(db, kind="security_audit", bot_id=BOT_ID,
                             severity="critical",
                             message=f"Security audit FAIL: {check['name']}: {check['detail']}{cve_suffix}")
            elif check["status"] == "warn":
                create_alert(db, kind="security_audit", bot_id=BOT_ID,
                             severity="warn",
                             message=f"Security audit WARN: {check['name']}: {check['detail']}{cve_suffix}")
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
