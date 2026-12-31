# Crocbot X

> **Rename before release:** "Crocbot X" is a working name only. Rename the project before wrapping up / publishing, to avoid trademark / copyright conflicts. Update the name, package, docs, and repo slug together.

Open-source, crew-run bot. Pay disabled, logged, revocable.

## What it is
A self-hosted Grok-style bot system: a FastAPI backend on your Linux
VPS calling the xAI Responses API, with a roster of bots (Time
Auditor first), an agent loop (watch → judge → log → rest), durable
resumable runs, and a trust layer that reviews every destructive or
outward-facing action before it runs. No money moves. No live
payments. Mainnet off.

**Architecture priorities, in order:** 1) isolation, 2) resource
limits, 3) clean state — principles, not workers. One worker per bot,
every worker gets all three: its own container, CPU/memory/disk caps,
and a fresh ephemeral scratch workspace per run.

## The crew

One pilot (Mar Quince Jem, founder), bots with one job each,
everything logged, everything revocable, creators paid first.
The loop is Quiet → Watch → Hype → Judge → Pay → Log → Rest —
and Pay is disabled, $0 moved. Full version: [`CREW.md`](CREW.md).

## Quick start (backend)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env
cd backend && uvicorn app.main:app --host 127.0.0.1 --port 8000
# /health, /ready, /metrics, /docs — dry-run chat at $0, no key needed
```

Or the original scaffold dry-run:
```bash
python3 -m crocbot_x --dry-run
```

## Structure
- `backend/` — FastAPI service (see `docs/BACKEND.md`)
  - `app/main.py` — app, `/health`, `/ready`, serves the UI at `/ui/`
  - `app/agent/` — engines (muse/pi/pocketpal/stub/xai), loop, durable runs, guardrails, tools, pay guard, per-bot worker
  - `app/local_model.py` — local-model client (PocketPal/Qwen on the Razr, dry-run, no network) + fit-check before loading
  - `app/rag.py` — Private RAG v1: local docs, keyword retrieval, cited (83 chunks, $0, no cloud)
  - `app/security_audit.py` — Security Auditor bot: hourly read-only checks, log-only, never fixes
  - `app/routers/` — chat (SSE), bots, handoffs, approvals, media, metrics, rag, security-audit
  - `routines/` — per-bot routine definitions (Machinist heartbeat, Security Auditor)
  - `tests/` — 102 pytest tests (backend suite + smoke test)
- `web/index.html` — working chat UI (no build step): sidebar roster,
  SSE chat, approvals panel, metrics, handoffs. Open at `/ui/`.
- `src/crocbot_x/` — original scaffold core
- `CREW.md` — one pilot, logged, revocable, creators paid first
- `docs/` — `BACKEND.md` (architecture), `ROADMAP.md`, `MACHINIST-ANATOMY.md`
- `docker-compose.yml` — Caddy + api + per-bot workers + Postgres + Redis (VPS)
- `Caddyfile`, `deploy/crocbot-x.service` — VPS deploy files
- `examples/` — (planned)

## Rules
- One pilot. Log first. Pay disabled until written go.
- Never store secrets in the repo. Use `.env`, never commit it.
- Destructive/outward actions need founder review first; timeout fails closed.
  Approvals are built now, not planned — see `docs/BACKEND.md` §5.
- The page in `ts-spaces` is a design blueprint, not the UI. The real
  UI is `web/index.html`, served at `/ui/`.

## License
Proprietary — NOXELS(TM) sealed, all rights reserved. See LICENSE and OWNERSHIP.md.

## Status, ENDS, and house rules

Publish: HOLD. Pay: OFF. This bot must not send, publish, or spend
without the owner's exact go; that hold is a feature, not a bug.

- **Creators first.** Creators keep their name, credit, and ownership.
  Credit is recorded before any distribution.
- **Receipts before claims.** Capabilities are claimed only where a
  test or dated log receipt exists in this repo. No receipt, no claim.
- **Dual cannon (Twin Cannon):** Jev = evil/build lane, Pikachu =
  good/counter-check lane, Jem = pilot and only verdict. Jev builds;
  Pikachu independently re-reads the same receipts. Both cannons must
  state the same facts, the same holds, and the same next step before
  anything moves. If they disagree, everything holds — publish HOLD,
  Pay OFF — until Jem decides. Neither cannon is Judge/Pay.
- Current state: see `STATUS.md`. End states required before any
  public move: see `ENDS.md`.
- No secrets, private, family, or financial information belongs in
  this repository. Tokens and credentials never enter the tree.
