# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Local-model client (Machinist).

Tina Huang, "Every Way To Run Open Source AI Models" (vehYE1DfkZg):
talk to a local model from code via localhost:11434 (Ollama), data never
leaves the device. Crocbot X already has a PocketPal engine
(backend/app/agent/engines.py, OpenAI-compatible /v1/chat/completions);
this module is the thin, testable client around any OpenAI-compatible
local endpoint — Ollama at http://127.0.0.1:11434/v1 by default, or the
PocketPal phone over Tailscale via POCKETPAL_BASE_URL.

Safety, from "Local AI Agents In 26 Minutes" (M-NTwkM3VwM):
- Default is dry-run: build and validate the payload, make NO network
  call. Live calls need live=True, explicitly, and only ever go to a
  local / tailnet address — never a public cloud endpoint.
- No API key is logged. No prompt is stored here.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE_URL = "http://127.0.0.1:11434/v1"
DEFAULT_MODEL = "qwen2.5:3b"
# "ollama" = docker-compose service name (profile local-llm, no
# published ports) — reachable only inside the compose network.
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "ollama"}


def is_local_url(base_url):
    """Parsed-host gate: loopback / compose service / Tailscale 100.x
    only. Prefix lookalikes (127.0.0.1.evil.example) are refused."""
    try:
        parts = urllib.parse.urlparse(base_url or "")
        host = parts.hostname or ""
    except ValueError:
        return False
    if parts.scheme != "http" or parts.username or parts.password:
        return False
    if host in _LOCAL_HOSTS:
        return True
    octets = host.split(".")
    return (len(octets) == 4 and octets[0] == "100"
            and all(o.isdigit() and 0 <= int(o) <= 255 for o in octets))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a local seat must never bounce us elsewhere


_OPENER = urllib.request.build_opener(_NoRedirect)


def resolve_base_url(explicit=None):
    """Env switch, explicit wins: OLLAMA_BASE_URL > POCKETPAL_BASE_URL >
    Ollama default. The two seats stay distinct in config; this only
    picks which local endpoint the thin client talks to."""
    return (explicit or os.environ.get("OLLAMA_BASE_URL")
            or os.environ.get("POCKETPAL_BASE_URL") or DEFAULT_BASE_URL)


def resolve_model(explicit=None):
    return (explicit or os.environ.get("OLLAMA_MODEL")
            or os.environ.get("POCKETPAL_MODEL") or DEFAULT_MODEL)


def probe_tags(base_url=None, timeout_s=5):
    """GET Ollama-native /api/tags (root = base_url minus trailing /v1).

    Live probe, explicit call only. Returns model names + elapsed_ms,
    or the rule-based fallback dict — never raises, never cloud."""
    base_url = resolve_base_url(base_url)
    if not is_local_url(base_url):
        return {"ok": False, "live": True,
                "error": "base_url must be a local or Tailscale address, not a public endpoint"}
    root = base_url.rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3]
    started = time.monotonic()
    try:
        with _OPENER.open(root + "/api/tags", timeout=timeout_s) as resp:
            body = json.loads(resp.read())
        names = [m.get("name") for m in body.get("models", []) if m.get("name")]
        return {"ok": True, "live": True, "base_url": base_url, "models": names,
                "elapsed_ms": round((time.monotonic() - started) * 1000)}
    except Exception as exc:  # noqa: BLE001 — honest fallback, never fake
        return {**fallback_reply(
            f"Ollama /api/tags not reachable at {root} "
            f"({type(exc).__name__}: {exc}); no cloud call attempted"),
            "live": True, "base_url": base_url}

# Model sizes (billions of params), tag-implied: the Ollama tag carries the
# size (qwen2.5:3b = 3B). Same list as Rogue hardware_fit.py — keep in sync.
# Anything not listed is unknown: never guess a size, verify first.
KNOWN_MODEL_B = {
    "qwen2.5:0.5b": 0.5, "qwen2.5:3b": 3.0, "qwen2.5:7b": 7.0,
    "qwen2.5:14b": 14.0, "llama3.2:3b": 3.0, "llama3.2": 3.0,
    "qwen2.5-coder:7b": 7.0,
}
GB_PER_B = 0.6  # Tina, "Every Size Local AI" (rPGJhrunbxo): ~0.6 GB/B at Q4


def model_size_b(model):
    """Parameter count (billions) for a known model tag, else None."""
    return KNOWN_MODEL_B.get((model or "").strip().lower())


def fit_check(model, ram_gb):
    """Fit check BEFORE loading: does this model fit this machine?

    Tina's formula: usable = 75% of RAM; max model = usable / 0.6 (B).
    needed = size_b * 0.6 GB. Returns a dict, never raises.
    """
    if not ram_gb or ram_gb <= 0:
        return {"ok": False, "fits": False, "error": "ram_gb must be a positive number"}
    size_b = model_size_b(model)
    if size_b is None:
        return {"ok": False, "fits": False, "model": model,
                "error": "model size unknown — check the model card / `ollama list` first, do not load blind"}
    usable = round(ram_gb * 0.75, 2)
    needed = round(size_b * GB_PER_B, 2)
    return {"ok": True, "fits": needed <= usable, "model": model, "size_b": size_b,
            "ram_gb": ram_gb, "usable_gb": usable, "max_model_b": round(usable / GB_PER_B, 1),
            "needed_gb": needed, "headroom_gb": round(usable - needed, 2),
            "note": ("fits" if needed <= usable else
                     "does not fit — pick a smaller model, do not load it")}


def fallback_reply(reason):
    """Graceful fallback when no model is loaded / reachable.

    Structured, honest, and cloud-free: the caller falls back to the
    rule-based / no-model path, logs the reason, and queues the work.
    Never silently calls a cloud model as a substitute — local does not
    mean a quiet cloud escalation.
    """
    return {"ok": False, "live": False, "fallback": "rule-based",
            "action": "log the reason, queue the work, do not call a cloud model",
            "error": reason}


def build_payload(prompt, model=DEFAULT_MODEL, system=None):
    """Build a chat-completions payload. Pure function, no network."""
    if not (prompt or "").strip():
        raise ValueError("prompt must not be empty")
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    return {"model": model, "messages": messages, "stream": False}


def check(base_url=DEFAULT_BASE_URL, model=DEFAULT_MODEL, live=False, timeout_s=5,
          ram_gb=None):
    """Validate the local-model setup.

    live=False (default): validates the URL and model name only, makes no
    network call. Returns {"ok": True, "live": False, ...}.
    ram_gb given: runs fit_check first — an oversize model is refused
    here, before any network call, with no load attempted.
    live=True: POSTs one tiny prompt to /chat/completions and returns the
    model's reply text. Only call with a local/tailnet base URL. If the
    server is not running / no model is loaded, returns a fallback dict
    (ok False, fallback "rule-based") instead of raising or faking a pass.
    """
    if not is_local_url(base_url):
        return {"ok": False, "live": live,
                "error": "base_url must be a local or Tailscale address, not a public endpoint"}
    if not model:
        return {"ok": False, "live": live, "error": "model must not be empty"}
    if ram_gb is not None:
        fit = fit_check(model, ram_gb)
        if not fit.get("fits"):
            return {"ok": False, "live": live, "model": model, "fit": fit,
                    "error": fit.get("error") or
                    f"model does not fit this machine: needs {fit['needed_gb']} GB, "
                    f"only {fit['usable_gb']} GB usable — pick a smaller model"}
    if not live:
        out = {"ok": True, "live": False, "base_url": base_url, "model": model,
               "note": "dry-run only — no network call made"}
        if ram_gb is not None:
            out["fit"] = fit_check(model, ram_gb)
        return out
    payload = build_payload("Say 'ok' and nothing else.", model=model)
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST")
    started = time.monotonic()
    try:
        with _OPENER.open(req, timeout=timeout_s) as resp:
            body = json.loads(resp.read())
        text = body["choices"][0]["message"]["content"]
        elapsed_ms = round((time.monotonic() - started) * 1000)
        usage = body.get("usage") or {}
        out = {"ok": True, "live": True, "base_url": base_url, "model": model,
               "model_returned": body.get("model"), "reply": text,
               "elapsed_ms": elapsed_ms, "usage": usage}
        done = usage.get("completion_tokens")
        if done and elapsed_ms:
            out["tok_per_s"] = round(done / (elapsed_ms / 1000), 1)
        return out
    except (ConnectionRefusedError, urllib.error.URLError) as exc:  # noqa: BLE001
        # Server not running, or no model loaded behind it. Say so plainly
        # and hand the caller the rule-based fallback — never fake a reply.
        return {**fallback_reply(
            f"local model server not reachable at {base_url} "
            f"({type(exc).__name__}: {exc}) — start Ollama (`ollama serve`) "
            f"or PocketPal first; no cloud call attempted"),
            "live": True, "base_url": base_url, "model": model}
    except Exception as exc:  # noqa: BLE001 — report, never raise, never fake a pass
        return {**fallback_reply(f"{type(exc).__name__}: {exc}; no cloud call attempted"),
                "live": True, "base_url": base_url, "model": model}
