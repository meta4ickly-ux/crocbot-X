# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Settings for the Crocbot X backend.

Secrets come only from the server-side environment / .env file (never
committed, never logged, never sent to the browser). ``.env`` is parsed
here with the stdlib only, so no extra dependency is needed.

Fail-closed env handling (ZD-012/234/449/510):
- The dotenv path is anchored to the repo root (``<root>/.env``,
  where README/.env.example put it), never the process CWD, so
  starting from ``backend/`` cannot silently miss it and a planted
  service-writable ``backend/.env`` is never read.
- ``CROCBOT_DISABLE_DOTENV=true`` (systemd unit) skips app-level
  dotenv entirely; systemd ``EnvironmentFile`` is then the only source.
- The parser handles BOM / ``export`` / quoted values / inline
  comments, and refuses duplicate keys, malformed lines, symlinks,
  and group/world-writable files instead of silently misparsing
  ``CROCBOT_ENV``/``CROCBOT_API_TOKEN`` into a fail-open state.
- ``CROCBOT_ENV`` defaults to ``prod`` and must be dev/test/prod;
  anything else refuses to start.
"""
from __future__ import annotations

import ipaddress
import math
import os
import re
import stat
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

VALID_ENVS = frozenset({"dev", "test", "prod"})
_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_DOTENV_ALLOWED = frozenset({
    "DATABASE_URL", "REDIS_URL", "DAILY_USER_BUDGET_USD", "ALLOWED_ORIGINS",
    "XAI_API_KEY", "XAI_BASE_URL", "XAI_MODEL", "XAI_CHEAP_MODEL", "XAI_CODE_MODEL",
    "POCKETPAL_BASE_URL", "POCKETPAL_MODEL", "POCKETPAL_API_KEY",
    "OLLAMA_BASE_URL", "OLLAMA_MODEL", "PI_BIN", "PI_PROVIDER", "PI_MODEL",
    "PI_SESSION_DIR", "CODEX_BIN", "OPENROUTER_API_KEY",
    "POSTGRES_PASSWORD", "REDIS_PASSWORD",
})


def _default_dotenv_path() -> Path:
    # backend/app/config.py -> repo root. In the Docker image this is
    # /.env (absent); compose/systemd supply the real environment.
    return Path(__file__).resolve().parents[2] / ".env"


def _parse_dotenv_value(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        return raw[1:-1]
    # Unquoted: an inline comment starts at whitespace + '#'.
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


def _load_dotenv(path: str | Path | None = None) -> None:
    if os.environ.get("CROCBOT_DISABLE_DOTENV", "").strip().lower() == "true":
        return
    dotenv = Path(path) if path is not None else _default_dotenv_path()
    try:
        st = dotenv.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise RuntimeError(f"refusing non-regular dotenv file: {dotenv}")
    if st.st_mode & 0o022:
        raise RuntimeError(
            f"refusing group/world-writable dotenv file: {dotenv} (chmod 600 it)"
        )
    seen: set[str] = set()
    with open(dotenv, encoding="utf-8-sig") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].lstrip()
            key, sep, value = line.partition("=")
            key = key.strip()
            if not sep or not _KEY_RE.match(key):
                raise RuntimeError(f"malformed dotenv line {dotenv}:{lineno}")
            if key in seen:
                raise RuntimeError(f"duplicate dotenv key {key} at {dotenv}:{lineno}")
            seen.add(key)
            # Key allowlist (ZD-176): a planted .env cannot inject
            # LD_PRELOAD/PATH/UVICORN_*/FORWARDED_ALLOW_IPS etc.
            if not (key.startswith("CROCBOT_") or key in _DOTENV_ALLOWED):
                raise RuntimeError(f"dotenv key {key} not allowlisted at {dotenv}:{lineno}")
            os.environ.setdefault(key, _parse_dotenv_value(value))


_load_dotenv()


def _env(name: str, default: str = "", *, aliases: tuple[str, ...] = ()) -> str:
    """Namespaced env read (ZD-453/762): empty/whitespace falls back to
    the safe default; CROCBOT_<name> wins over a generic ambient name."""
    for key in (f"CROCBOT_{name}", name, *aliases):
        raw = os.environ.get(key)
        if raw is not None and raw.strip() != "":
            return raw.strip()
    return default


def _csv(name: str, default: str = "") -> list[str]:
    raw = _env(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


_PLACEHOLDERS = frozenset({
    "changeme", "change-me", "password", "secret", "token", "test",
    "example", "placeholder", "your-token-here", "xxxxxxxx",
})


def _is_placeholder(value: str) -> bool:
    v = (value or "").strip().lower()
    return v in _PLACEHOLDERS or v.startswith("changeme") or set(v) <= {"x", "*"}


@dataclass
class Settings:
    env: str = field(default_factory=lambda: os.environ.get("CROCBOT_ENV", "prod"))
    host: str = field(default_factory=lambda: _env("HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.environ.get("CROCBOT_PORT", "8000")))

    # Model provider (xAI Responses API). Empty key = stub engine, $0.
    xai_api_key: str = field(default_factory=lambda: os.environ.get("XAI_API_KEY", ""))
    xai_base_url: str = field(
        default_factory=lambda: os.environ.get("XAI_BASE_URL", "https://api.x.ai/v1")
    )
    xai_model: str = field(default_factory=lambda: _env("XAI_MODEL", "grok-4.7"))
    xai_cheap_model: str = field(
        default_factory=lambda: os.environ.get("XAI_CHEAP_MODEL", "grok-4.3")
    )
    xai_code_model: str = field(
        default_factory=lambda: os.environ.get("XAI_CODE_MODEL", "grok-build-0.1")
    )

    # Saved OpenRouter key wins over ambient OPENROUTER_API_KEY
    # (ZD-819): ambient alone is used only when nothing is saved, and
    # its source is surfaced via openrouter_key_source.
    openrouter_saved_key: str = field(
        default_factory=lambda: os.environ.get("CROCBOT_OPENROUTER_SAVED_KEY", "")
    )
    openrouter_ambient_key: str = field(
        default_factory=lambda: os.environ.get("OPENROUTER_API_KEY", "")
    )

    # PocketPal local API server (Plus, OpenAI-compatible, POC, no TLS).
    # Empty key = no auth header. Never log the key.
    pocketpal_base_url: str = field(
        default_factory=lambda: _env("POCKETPAL_BASE_URL", "http://127.0.0.1:8080/v1")
    )
    pocketpal_model: str = field(
        default_factory=lambda: os.environ.get(
            "POCKETPAL_MODEL", "Qwen2.5-3B-Instruct-Q4_K_M"
        )
    )
    pocketpal_api_key: str = field(
        default_factory=lambda: os.environ.get("POCKETPAL_API_KEY", "")
    )

    # Ollama seat (OpenAI-compatible /v1 + native /api/tags on 11434).
    # Distinct from PocketPal: phones are the live local seat today;
    # Ollama is design/mock-proven only until a named seat returns a
    # live receipt. No key. Local/tailnet bind only, never public.
    ollama_base_url: str = field(
        default_factory=lambda: _env("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1")
    )
    ollama_model: str = field(
        default_factory=lambda: os.environ.get("OLLAMA_MODEL", "qwen2.5:3b")
    )

    # Database: SQLite file by default (local dev). Postgres on the VPS
    # via DATABASE_URL=postgresql+psycopg://user:pass@postgres:5432/crocbot
    database_url: str = field(
        default_factory=lambda: _env("DATABASE_URL", "sqlite:///./data/crocbot.db")
    )
    redis_url: str = field(
        default_factory=lambda: _env("REDIS_URL", "")
    )  # optional, VPS only

    # Engine selection: muse (default, in-process), pi, stub, xai,
    # pocketpal (PocketPal local API server on a phone).
    # "codex" was retired in Phase 1 ("our code", Dec 2026): the
    # OpenAI account behind it was cut; coding turns go to "pi"
    # with a local model instead. get_engine("codex") is now an error.
    default_engine: str = field(
        default_factory=lambda: _env("ENGINE", "stub")  # ZD-238: no network by default
    )
    # Retained only for the retired CodexEngine class (kept
    # unregistered so the Apache-2.0 CLI is not deleted). Unused
    # by any registered engine; do not point anything at it.
    codex_bin: str = field(default_factory=lambda: os.environ.get("CODEX_BIN", "codex"))
    pi_bin: str = field(default_factory=lambda: _env("PI_BIN", "pi"))
    # Pi local model (Phase 1, "our code"): Pi runs against a local
    # model on an Ollama (or other OpenAI-compatible) server declared
    # in Pi's models.json. Default: ollama/qwen2.5-coder:7b, $0, no
    # account, no key. A caller may pass another local model id.
    pi_provider: str = field(default_factory=lambda: os.environ.get("PI_PROVIDER", "ollama"))
    pi_model: str = field(
        default_factory=lambda: os.environ.get("PI_MODEL", "ollama/qwen2.5-coder:7b")
    )
    pi_session_dir: str = field(
        default_factory=lambda: _env("PI_SESSION_DIR", os.path.expanduser("~/.pi/agent/sessions"))
    )
    engine_timeout_s: int = field(
        default_factory=lambda: int(os.environ.get("CROCBOT_ENGINE_TIMEOUT_S", "120"))
    )
    max_steps: int = field(
        default_factory=lambda: int(os.environ.get("CROCBOT_MAX_STEPS", "10"))
    )
    # Per-turn token budget (estimated at ~4 chars/token) and history
    # budget: a turn's prompt (system + history + user text) is
    # truncated to these before it reaches an engine (M-13).
    turn_token_budget: int = field(
        default_factory=lambda: int(os.environ.get("CROCBOT_TURN_TOKEN_BUDGET", "8000"))
    )
    history_char_budget: int = field(
        default_factory=lambda: int(os.environ.get("CROCBOT_HISTORY_CHAR_BUDGET", "12000"))
    )
    # Concurrent engine calls (M-13): the agent loop holds a semaphore
    # so a burst of parallel turns cannot exhaust workers / run up cost.
    max_concurrent_engine_calls: int = field(
        default_factory=lambda: int(
            os.environ.get("CROCBOT_MAX_CONCURRENT_ENGINE_CALLS", "4"))
    )
    # Per-turn cost ceiling in USD (H-2): a turn aborts when its
    # running cost estimate crosses min(remaining daily budget, this).
    # 0 (or empty) = the remaining daily budget is the ceiling.
    turn_cost_ceiling_usd: float = field(
        default_factory=lambda: float(
            os.environ.get("CROCBOT_TURN_COST_CEILING_USD", "0") or 0)
    )

    # Budgets / limits. $5/user/day default, hard stop (research report §5).
    # The budget is keyed to the authenticated identity (H-2), never to
    # a client-supplied user_id field.
    daily_budget_usd: float = field(
        default_factory=lambda: float(_env("DAILY_USER_BUDGET_USD", "5"))
    )
    rate_limit_per_min: int = field(
        default_factory=lambda: int(os.environ.get("CROCBOT_RATE_LIMIT_PER_MIN", "60"))
    )
    # Hosts the rate limiter trusts for X-Forwarded-For (M-11). Caddy
    # is the only reverse proxy in front of this API; when the direct
    # client is a private/loopback address (the Caddy container, or
    # localhost in dev) the first X-Forwarded-For entry is the real
    # client. Extra entries may be listed here (comma-separated).
    trusted_proxies: list[str] = field(
        default_factory=lambda: _csv("CROCBOT_TRUSTED_PROXIES", "")
    )

    # In-app auth (C-2): one shared API token, env-only, compared in
    # constant time (see app/auth.py). Unset + CROCBOT_ENV=dev means
    # explicit loopback dev only (CROCBOT_ALLOW_INSECURE_DEV_AUTH);
    # unset otherwise refuses to serve /api/v1/* (fail closed). The founder sets this on the VPS.
    api_token: str = field(
        default_factory=lambda: os.environ.get("CROCBOT_API_TOKEN", "")
    )
    # Explicit loopback-dev escape hatch (ZD-012): only honoured with
    # env dev/test, a loopback bind host, and a loopback client.
    allow_insecure_dev_auth: bool = field(
        default_factory=lambda: os.environ.get(
            "CROCBOT_ALLOW_INSECURE_DEV_AUTH", "false"
        ).strip().lower() == "true"
    )

    @property
    def openrouter_api_key(self) -> str:
        return self.openrouter_saved_key or self.openrouter_ambient_key

    @property
    def openrouter_key_source(self) -> str:
        if self.openrouter_saved_key:
            return "saved"
        return "ambient" if self.openrouter_ambient_key else "none"

    def __post_init__(self) -> None:
        # --- env / engine normalization (ZD-648/762) ---
        self.env = str(self.env or "prod").strip().lower() or "prod"
        if self.env not in VALID_ENVS:
            raise ValueError(
                f"CROCBOT_ENV must be one of {sorted(VALID_ENVS)}, got {self.env!r}"
            )
        self.default_engine = str(self.default_engine or "stub").strip().lower()
        if self.default_engine not in ("muse", "xai", "pi", "stub", "pocketpal", "ollama"):
            raise ValueError(f"unknown CROCBOT_ENGINE {self.default_engine!r}")
        self.host = str(self.host or "127.0.0.1").strip() or "127.0.0.1"
        # --- empty-string safe defaults (ZD-453) ---
        for attr, default in (
            ("pi_session_dir", os.path.expanduser("~/.pi/agent/sessions")),
            ("data_dir", "./data"), ("workdir", "."),
            ("xai_base_url", "https://api.x.ai/v1"),
            ("pocketpal_base_url", "http://127.0.0.1:8080/v1"),
            ("ollama_base_url", "http://127.0.0.1:11434/v1"),
            ("database_url", "sqlite:///./data/crocbot.db"),
        ):
            if not str(getattr(self, attr) or "").strip():
                setattr(self, attr, default)
            else:
                setattr(self, attr, str(getattr(self, attr)).strip())
        # --- numeric bounds (ZD-208/348/546/904) ---
        def _int(name, lo, hi):
            v = int(getattr(self, name))
            if not lo <= v <= hi:
                raise ValueError(f"{name} must be {lo}..{hi}, got {v}")
            setattr(self, name, v)
        _int("port", 1, 65535)
        _int("engine_timeout_s", 5, 600)
        _int("approval_timeout_s", 10, 86400)
        _int("max_steps", 1, 100)
        _int("max_message_chars", 1, 100000)
        _int("turn_token_budget", 100, 1000000)
        _int("history_char_budget", 100, 1000000)
        _int("max_concurrent_engine_calls", 1, 64)
        _int("rate_limit_per_min", 1, 100000)
        for name in ("daily_budget_usd", "turn_cost_ceiling_usd"):
            v = float(getattr(self, name))
            if not math.isfinite(v) or v < 0 or v > 100000:
                raise ValueError(f"{name} must be finite 0..100000, got {v}")
            setattr(self, name, v)
        # --- token strength / placeholder (ZD-429/760) ---
        raw_token = self.api_token or ""
        if raw_token != raw_token.strip():
            raise ValueError("CROCBOT_API_TOKEN must not be whitespace-padded")
        self.api_token = raw_token.strip()
        if self.env == "prod" and self.api_token:
            if len(self.api_token) < 32 or _is_placeholder(self.api_token):
                raise ValueError(
                    "CROCBOT_API_TOKEN in prod must be >=32 chars and not a placeholder")
        # --- CORS prod (ZD-452) ---
        self.allowed_origins = [o.strip() for o in self.allowed_origins if o.strip()]
        if self.env == "prod":
            if "*" in self.allowed_origins:
                raise ValueError("prod ALLOWED_ORIGINS must not contain '*'")
            # Localhost defaults are dropped in prod (never served);
            # explicit prod origins are kept.
            self.allowed_origins = [
                o for o in self.allowed_origins
                if (urllib.parse.urlparse(o).hostname or "") not in ("localhost", "127.0.0.1", "::1")]
        # --- base-URL pinning (ZD-213/238) ---
        def _check_url(name, *, https_host=None, private_only=False):
            url = getattr(self, name)
            parsed = urllib.parse.urlparse(url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise ValueError(f"{name} must be an http(s) URL, got {url!r}")
            if parsed.username or parsed.password:
                raise ValueError(f"{name} must not embed credentials")
            if https_host and (parsed.scheme != "https" or parsed.hostname != https_host):
                raise ValueError(f"{name} must be https://{https_host}/... (pinned)")
            if private_only:
                host = parsed.hostname
                try:
                    addr = ipaddress.ip_address(host)
                    ok = addr.is_private or addr.is_loopback
                except ValueError:
                    ok = host in ("localhost",) or host.endswith(".local") or host.endswith(".ts.net")
                if not ok:
                    raise ValueError(f"{name} host must be private/loopback, got {host!r}")
        _check_url("xai_base_url", https_host="api.x.ai")
        _check_url("pocketpal_base_url", private_only=True)
        _check_url("ollama_base_url", private_only=True)
        # --- DATABASE_URL allowlist (ZD-730/733) ---
        db = self.database_url
        if "uri=" in db or "mode=" in db:
            raise ValueError("DATABASE_URL sqlite uri/mode params are refused")
        scheme = db.split(":", 1)[0].lower()
        if scheme.split("+")[0] not in ("sqlite", "postgres", "postgresql"):
            raise ValueError(f"DATABASE_URL scheme {scheme!r} not allowed")
        if scheme == "sqlite" and db not in ("sqlite:///:memory:",):
            path = db.split("sqlite:///", 1)[-1] if "sqlite:///" in db else ""
            if not path or path.startswith("/") and ".." in path:
                raise ValueError("DATABASE_URL sqlite path invalid")
        # --- trusted proxies must be IPs/CIDRs (ZD-011) ---
        for entry in self.trusted_proxies:
            try:
                ipaddress.ip_network(entry, strict=False)
            except ValueError as exc:
                raise ValueError(f"CROCBOT_TRUSTED_PROXIES entry {entry!r} is not an IP/CIDR") from exc
        # --- startup posture (ZD-761): warn, never silent ---
        self.posture_warnings: list[str] = []
        if self.env == "prod":
            if not self.api_token:
                self.posture_warnings.append("prod with no CROCBOT_API_TOKEN (API fails closed 503)")
            if self.enable_docs:
                self.posture_warnings.append("prod docs enabled")
            if self.allow_shell:
                self.posture_warnings.append("prod shell tool enabled")
            if self.host in ("0.0.0.0", "::"):
                self.posture_warnings.append(f"prod bind {self.host} (proxy must be the only entry)")

    # FastAPI docs (/docs, /redoc, /openapi.json) are disabled in prod
    # unless this is explicitly true (C-2).
    enable_docs: bool = field(
        default_factory=lambda: os.environ.get("CROCBOT_ENABLE_DOCS", "false").lower()
        == "true"
    )
    # Chat message cap (M-13).
    max_message_chars: int = field(
        default_factory=lambda: int(os.environ.get("CROCBOT_MAX_MESSAGE_CHARS", "4000"))
    )
    approval_timeout_s: int = field(
        default_factory=lambda: int(os.environ.get("CROCBOT_APPROVAL_TIMEOUT_S", "900"))
    )

    # Fetch tool: default-deny. Only these hostnames may be fetched.
    fetch_allowlist: list[str] = field(
        default_factory=lambda: _csv("CROCBOT_FETCH_ALLOWLIST", "")
    )
    allowed_origins: list[str] = field(
        default_factory=lambda: _csv(
            "ALLOWED_ORIGINS", "http://localhost:3000,http://localhost:5173"
        )
    )
    # Working directory the CLI engines and file tools may touch.
    workdir: str = field(
        default_factory=lambda: _env("WORKDIR", ".")
    )
    data_dir: str = field(
        default_factory=lambda: _env("DATA_DIR", "./data")
    )

    # Shell tool is off unless the deployer explicitly enables it.
    allow_shell: bool = field(
        default_factory=lambda: os.environ.get("CROCBOT_ALLOW_SHELL", "false").lower()
        == "true"
    )


settings = Settings()
