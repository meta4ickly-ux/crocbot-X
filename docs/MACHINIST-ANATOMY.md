# Machinist Anatomy — Local AI Agents, In Our Terms

Source: Tina Huang, "Local AI Agents In 26 Minutes" (M-NTwkM3VwM), "Hermes Agent Fundamentals In 29 Minutes" (5_N84t1rUU0), "My FULL OpenClaw Setup" (oOCN30ulVyo). Study only — no 24/7 run until the safety list below is in writing and the founder signs it.

## The anatomy (Tina's Inky / Hermes / OpenClaw, mapped to us)

| Part | Tina's term | Ours |
|---|---|---|
| Home | the machine it lives on, 24/7 | Hostinger VPS 2.24.91.164 (24/7 home). Razr is the portable node, not the home. |
| Brain | the model | Qwen 2.5 3B-Instruct Q4 on the Razr (PocketPal, routine/monitoring). Bigger model only on deliberate escalation — never automatic. |
| Mouth + ears | the chat channel | Crocbot X chat UI at /ui/ (behind Caddy auth). Tailscale is the private mouth-and-ears, not Telegram/Discord. |
| Memory | plain text files | Postgres memory + `data/memory/<bot-id>.md` per bot (already built). Read-only for the agent on decisions; the founder writes the decisions. |
| Tools / skills | what it can do | Crocbot X allowlist only. Each bot has its own tools; a tool is never added silently. |
| Heartbeat | scheduled cron | ONE heartbeat at a time — see `routines/machinist-heartbeat.json` (7am brief, Time Auditor, log-only, not deployed yet). |
| Eyes | screen control | NOT built. No screen control, no phone control, no browser takeover by an agent. |

## Hermes, in our terms

Hermes Agent (Nous Research, open-source) is a self-improving local agent: it learns from its work and keeps memory across sessions. Our version of that is the Crocbot X memory-both-ways design plus the weekly review routine (judge-spec.md §12): read the log, count the top PASS cause, fix it in one versioned change. The learning is in the log and the spec, not in a model retraining itself on its own.

## OpenClaw, in our terms

OpenClaw's setup is: hardware, onboarding, mission control, Discord, projects, GitHub, multi-agent framework, security check, memory fixes. Ours is the same shape minus Discord: VPS hardware, Caddy auth, Crocbot X UI, GitHub repo, one-bot-one-job roster, Security Auditor hourly checks, plain-file memory. The part we do NOT copy is the always-on autonomous run with email/file access.

## Fit check + fallback (Nov 17 — "Every Size Local AI" rPGJhrunbxo, "Every Way To Run Open Source AI Models" vehYE1DfkZg)

- Fit check before loading: `backend/app/local_model.py::fit_check` —
  usable RAM = 75% of total, max model = usable ÷ 0.6 (Q4, ~0.6 GB per
  billion params). Razr 16 GB → 12 GB usable, ~20B max; VPS 8 GB → 6 GB
  usable, ~10B max. Qwen 2.5 3B needs 1.8 GB — fits both. 7B needs 4.2 GB —
  fits the VPS but tight (1.8 GB headroom). 14B needs 8.4 GB — does NOT fit
  the VPS and is refused before any call. Unknown model tag = refused, do
  not load blind. Same size list as Rogue `hardware_fit.py` — keep in sync.
- Graceful fallback: if the local server is not running or no model is
  loaded, `check(live=True)` returns `{"ok": False, "fallback": "rule-based"}`
  with the reason and "no cloud call attempted" — the caller logs, queues,
  and uses the rule-based path. Never silently escalate to a cloud model.
- Dry-run stays the default: `check()` makes no network call. Live calls
  need `live=True` and a local/tailnet URL only.
- Run-book for all 4 ways to run a model: `~/workspace/your_files/rogue-nov16/run-model-4-ways.md`.

## Safety — non-negotiable (Tina's warning, our rule)

- Run on a wiped, dedicated machine — the VPS is the dedicated machine; the Razr is the founder's personal phone, so the agent on it only answers, never acts.
- Vet every skill before it is added. A skill is code the agent can run.
- Daily security audit first (Security Auditor, hourly, log-only), then a 7am brief. Never five heartbeat jobs at once.
- Pay disabled. No autonomous pay, send, or delete — ever. Guardrails review destructive/outward actions, and they fail closed.
- Local does not always mean fully private: a local framework can still call a cloud model. Our local path is Qwen on-device or the VPS; any cloud call is a deliberate, logged escalation.
