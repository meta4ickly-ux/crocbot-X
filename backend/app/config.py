"""Settings for the Crocbot X backend.

Secrets come only from the server-side environment / .env file (never
committed, never logged, never sent to the browser). ``.env`` is parsed
here with the stdlib only, so no extra dependency is needed.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _load_dotenv(path: str = ".env") -> None:
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                os.environ.setdefault(key, value)
    except FileNotFoundError:
        pass


_load_dotenv()


def _csv(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass
class Settings:
    env: str = field(default_factory=lambda: os.environ.get("CROCBOT_ENV", "dev"))
    host: str = field(default_factory=lambda: os.environ.get("CROCBOT_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.environ.get("CROCBOT_PORT", "8000")))

    # Model provider (xAI Responses API). Empty key = stub engine, $0.
    xai_api_key: str = field(default_factory=lambda: os.environ.get("XAI_API_KEY", ""))
    xai_base_url: str = field(
        default_factory=lambda: os.environ.get("XAI_BASE_URL", "https://api.x.ai/v1")
    )
    xai_model: str = field(default_factory=lambda: os.environ.get("XAI_MODEL", "grok-4.7"))
    xai_cheap_model: str = field(
        default_factory=lambda: os.environ.get("XAI_CHEAP_MODEL", "grok-4.3")
    )
    xai_code_model: str = field(
        default_factory=lambda: os.environ.get("XAI_CODE_MODEL", "grok-build-0.1")
    )

    # PocketPal local API server (Plus, OpenAI-compatible, POC, no TLS).
    # Empty key = no auth header. Never log the key.
    pocketpal_base_url: str = field(
        default_factory=lambda: os.environ.get(
            "POCKETPAL_BASE_URL", "http://127.0.0.1:8080/v1"
        )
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
        default_factory=lambda: os.environ.get(
            "OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1"
        )
    )
    ollama_model: str = field(
        default_factory=lambda: os.environ.get("OLLAMA_MODEL", "qwen2.5:3b")
    )

    # Database: SQLite file by default (local dev). Postgres on the VPS
    # via DATABASE_URL=postgresql+psycopg://user:pass@postgres:5432/crocbot
    database_url: str = field(
        default_factory=lambda: os.environ.get(
            "DATABASE_URL", "sqlite:///./data/crocbot.db"
        )
    )
    redis_url: str = field(
        default_factory=lambda: os.environ.get("REDIS_URL", "")
    )  # optional, VPS only

    # Engine selection: muse (default, in-process), pi, stub, xai,
    # pocketpal (PocketPal local API server on a phone).
    # "codex" was retired in Phase 1 ("our code", Dec 2026): the
    # OpenAI account behind it was cut; coding turns go to "pi"
    # with a local model instead. get_engine("codex") is now an error.
    default_engine: str = field(
        default_factory=lambda: os.environ.get("CROCBOT_ENGINE", "pocketpal")
    )
    # Retained only for the retired CodexEngine class (kept
    # unregistered so the Apache-2.0 CLI is not deleted). Unused
    # by any registered engine; do not point anything at it.
    codex_bin: str = field(default_factory=lambda: os.environ.get("CODEX_BIN", "codex"))
    pi_bin: str = field(default_factory=lambda: os.environ.get("PI_BIN", "pi"))
    # Pi local model (Phase 1, "our code"): Pi runs against a local
    # model on an Ollama (or other OpenAI-compatible) server declared
    # in Pi's models.json. Default: ollama/qwen2.5-coder:7b, $0, no
    # account, no key. A caller may pass another local model id.
    pi_provider: str = field(default_factory=lambda: os.environ.get("PI_PROVIDER", "ollama"))
    pi_model: str = field(
        default_factory=lambda: os.environ.get("PI_MODEL", "ollama/qwen2.5-coder:7b")
    )
    pi_session_dir: str = field(
        default_factory=lambda: os.environ.get(
            "PI_SESSION_DIR", os.path.expanduser("~/.pi/agent/sessions")
        )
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
        default_factory=lambda: float(os.environ.get("DAILY_USER_BUDGET_USD", "5"))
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
    # local loopback dev only; unset + CROCBOT_ENV=prod refuses to
    # serve /api/v1/* (fail closed). The founder sets this on the VPS.
    api_token: str = field(
        default_factory=lambda: os.environ.get("CROCBOT_API_TOKEN", "")
    )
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
        default_factory=lambda: os.environ.get("CROCBOT_WORKDIR", ".")
    )
    data_dir: str = field(
        default_factory=lambda: os.environ.get("CROCBOT_DATA_DIR", "./data")
    )

    # Shell tool is off unless the deployer explicitly enables it.
    allow_shell: bool = field(
        default_factory=lambda: os.environ.get("CROCBOT_ALLOW_SHELL", "false").lower()
        == "true"
    )


settings = Settings()
