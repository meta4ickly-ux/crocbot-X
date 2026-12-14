# Crocbot X — Roster Revived (applied Dec 11, 2026)

> **APPLIED Dec 11, 2026 on the founder's go.** The Dec 6 cut list below
> was cancelled, not executed: all 13 cut/placeholder bots were re-seeded
> with charters (agents-revived-dec11.md), ids stable, teams in the
> `owner` field (crocbot-roster 13, pilots-desk 3, open-loop-crew 1,
> creator-track 1, home-crew 1). Title Judge and Fuel Log are parked
> hidden; 17 visible, 19 total. Engine default is pocketpal, model
> labels are Qwen2.5-3B-Instruct-Q4_K_M or rule-based, no grok label
> remains in the seed. Local commit only — no push (git divergence with
> origin unresolved), no VPS deploy yet.
>
> The original Dec 6 draft is preserved below for the log.

---

# Crocbot X — Solid Roster (DRAFT, Dec 6, 2026)

> **DRAFT ONLY. Nothing in this file has been applied.**
> `backend/app/db.py` is untouched. No commit, no push, no deploy.
> The founder approves this cut list before anything is removed from code.
> Cut bots are removed from the *proposed roster* — they stay in git
> history and can be re-seeded later by name if the founder wants one back.

## What this is for

Gundam X first, maxxEFF way. Not Buzz, not a general-purpose bot shelf.

- **Gundam X:** internal offline-first evaluation/proving lab around the
  existing Judge (decided Dec 2). Judge stays the decider
  (Watch → Judge → Pay-guard → Log, 11/11 PASS, rule-based, Qwen
  second opinion only). Gundam X is the forge *around* it: uncertain
  → rule → test → spec version. Crafter's creator mech is parked on
  its own separate track until explicit sign-off on 'Judge-in-the-open'.
- **maxxEFF:** Muse = inspiration/orchestrator, Jev = spark,
  Qwen 2.5 3B on the Razr via PocketPal = the local engine,
  Grok = sum of everything, heavy lift API-only, never default,
  never private data/keys.
- **Engines in all cars:** one shared Qwen, not 11 copies. Every kept
  bot that needs a model gets the PocketPal engine
  (`backend/app/agent/engines.py`, `PocketPalEngine`), with the
  Machinist fit-check (`backend/app/local_model.py::fit_check`) first
  and fallback to rule-based/stub if the Razr is offline. A fallback
  never silently escalates to a cloud model.
- **Pay DISABLED, $0 moves.** Judge rule-based path is the shipped path.

## Jem5 — where they live (checked, Dec 6)

The Jem5 study buddies are **not** Crocbot bots and are not covered
by this roster. Verified by grep: no Alchemist, Crafter, Rogue, or
Sage bot exists in `backend/app/db.py` or the backend; Machinist
exists only as the `local_model.py` module + `docs/MACHINIST-ANATOMY.md`,
not as a bot. Jem5 live in `~/workspace/llamaxia-bridge/` (Judge spec,
`alchemist-judge-agent.py`, `judge_log_sql.py`, `hardware_fit.py`,
`local_model` client) and the study guides
(`~/workspace/goals/llamaxia/files/buddy-study-groups-nov21.md`).
The Crocbot `llamaXia Judge` bot is the bridge point — same Judge,
same spec — not a second copy of Alchemist.

## The cut — every extra, removed outright

Founder call, Dec 6: "Remove any extra we don't need." These are
**removed from the proposed roster**, not hidden. Reason per bot:

| # | Bot | Verdict | Reason (one line) |
|---|---|---|---|
| 1 | Time Auditor | **KEEP** | Core. Founder-decided daily log-only watch; Gundam X needs the time log. |
| 2 | Calorie Tracker | **REMOVE** | No founder use on record; copied from the Grok reference image, no lab role. |
| 3 | Technical Explainer | **REMOVE** | Duplicates Researcher (plain-language briefs) and Sage's explain/prompt role; no distinct lab job. |
| 4 | David Todoist | **REMOVE** | Founder-confirmed unnecessary Dec 6: David Ondrej's bot from the SuperBot reference image; we have no David on the crew. Not renamed to Founder Todoist — a rename would invent a use that does not exist; if the founder wants his own task bot later, seed it by name then. |
| 5 | GitHub Viewer | **KEEP** | Core for what's next: reads repos/issues/PRs for the git wiring and the Judge-in-the-open review. |
| 6 | YouTube Titles | **REMOVE** | Creator-side, not lab-side; parked with Crafter's creator mech until the Judge-in-the-open sign-off. Returns only with that track. |
| 7 | New Discord Manager | **REMOVE** | No Discord use: the Research Dept Discord was deleted Nov 5, 2026; the crew runs without Discord. |
| 8 | Developer | **KEEP** | Core: the hands that write/fix code and tests in the Gundam X forge, never merges without founder approval. |
| 9 | Researcher | **KEEP** | Core: evidence-first research briefs with sources — Rogue's proof work needs a reader, not just a watcher. |
| 10 | Inbox | **REMOVE** | No lab role; drafting replies is already Muse's job in-chat with the founder. Triage can return if the founder asks for it. |
| 11 | Security Auditor | **KEEP** | Core. Hourly read-only audit, log-only, never fixes — the safety floor under the whole lab. |
| 12 | llamaXia Judge | **KEEP** | Core. The Judge itself; rule-based 11/11 is the shipped path, Qwen second opinion only. |
| — | Hidden Bot 1–7 | **REMOVE (all 7)** | Placeholders with no job, no prompt, no tools — copied counts from the reference image, never configured. Deleted outright, not kept as hidden slots; a new bot gets seeded by name when it earns a job. |

**Cut: 6 named bots + 7 hidden placeholders. Kept: 6 bots.**

## The solid roster — final list

| id | Name | One-line job | Engine | Schedule |
|---|---|---|---|---|
| `time-auditor` | Time Auditor | Watches how time is spent, flags leaks, logs them. Never asks, never messages, never interrupts. | pocketpal (Qwen 2.5 3B) for short summaries; fallback rule-based / stub | Daily 09:00 (`0 9 * * *`) + on-demand |
| `security-auditor` | Security Auditor | Hourly read-only security audit (Caddy, auth, API, DB, Redis, disk, ports, failed logins, .env). Log-only, never fixes. | None — rule-based checks in code (`security_audit.py`), no model | Hourly (`0 * * * *`) + on-demand |
| `llamaxia-judge` | llamaXia Judge | Watch → Judge → Pay-guard → Log. Pay disabled, $0 moves. | Rule-based 11/11 (shipped path); pocketpal Qwen as second opinion only | On-demand (lab runs) |
| `developer` | Developer | Writes/fixes code, writes tests, reports one short summary. Never merges, deploys, or deletes without founder approval. | pocketpal (Qwen 2.5 3B); fallback stub. Grok (xai engine) only on deliberate founder escalation, never default. | On-demand, approval required for writes |
| `researcher` | Researcher | Researches a topic, returns a short brief: what is true, what is unverified, sources. Never presents unverified as fact. | pocketpal (Qwen 2.5 3B); fallback stub | On-demand |
| `github-viewer` | GitHub Viewer | Reads repos, issues, PRs, summarises with file paths and line numbers. | pocketpal (Qwen 2.5 3B); fallback stub | On-demand |

Notes on the kept six:

- **One engine, shared.** All four model bots point at the same
  PocketPal/Qwen 2.5 3B on the Razr over Tailscale. The Razr cannot
  run separate copies per bot.
- **Fallback is rule-based/stub, never cloud.** If the Razr is off or
  the model is unloaded, the bot logs the reason, queues the work,
  and uses the rule-based path (`local_model.py::fallback_reply`).
- **Time Auditor and Security Auditor stay as the founder decided:**
  log-only / read-only, no messages, no interrupts, no fixes.
- **Judge stays rule-based.** Qwen's second opinion never overrides
  a rule-based verdict; uncertain still = PASS, human review.

## Mismatches found (roster vs engines vs Gundam X plan)

These are in the code today and the solid roster does not fix them
by itself — they need the founder's call / a code change, listed
under "Still needs founder's call" below:

1. **Default engine is still `muse`, not pocketpal.**
   `backend/app/config.py`: `CROCBOT_ENGINE` defaults to `"muse"`,
   and the Muse engine falls back to the **stub** when no XAI key
   is set. Today most bots effectively answer with the stub.
   Wiring pocketpal as the default is the actual engine change.
2. **Default PocketPal model is wrong.** `config.py` defaults
   `POCKETPAL_MODEL` to `Qwen2.5-0.5B-Instruct`, but the live model
   on the Razr is `Qwen2.5-3B-Instruct-Q4_K_M` (BACKEND.md §6.1).
   The 0.5B default must be changed when the engine is wired, or
   bots will ask for a model that is not loaded.
3. **PocketPal `available()` probe will report the phone unreachable
   even when it works.** `PocketPalEngine.available()` probes
   `GET /models`, which the PocketPal POC does not implement
   (BACKEND.md §6.1: `GET /v1/models` returns an empty reply;
   `chat/completions` is the working endpoint, verified live Nov 15
   over Tailscale). A fit/availability check that trusts `/models`
   will mark the engine dead while chat works. Probe via a tiny
   `chat/completions` call, or treat `/models` failure as "unknown,
   try chat".
4. **Seed model labels are Grok, not Qwen.** Every seed bot lists
   `model: grok-4.3 / grok-4.7 / grok-build-0.1`, and
   `models.py` defaults to `grok-4.7`. With no XAI key configured
   those labels name a model that cannot run. When the roster is
   applied, the kept bots' `model` fields need to become
   `Qwen2.5-3B-Instruct-Q4_K_M` (pocketpal) — except Security
   Auditor (no model) and the Judge (rule-based first).
5. **Grok is not actually wired today.** The xai engine needs
   `XAI_API_KEY`, which is unset; no live xAI call has ever been
   made from this backend. "Grok = sum, heavy lift API-only" is a
   plan, not a live path — it needs a key (founder's call, via the
   vault, never in chat) before any escalation can happen.
6. **Jem5 are not in Crocbot at all** (see above). Nothing in this
   roster adds them; if the founder wants the buddies as Crocbot
   bots, that is a separate seeding decision — do not conflate the
   lab crew (bridge) with the shell crew (Crocbot).
7. **Local git is one commit behind origin.** Local HEAD is
   `acdd841`; `origin/main` is `0ac40cf` ("Security Auditor: CVE-ID
   tagging + kernel_version check"). The task brief said local
   matches origin at `0ac40cf` — it does not, as of this audit.
   Nothing was fetched, committed, or pushed here, per instructions.
   Uncommitted local state is unchanged: `README.md` modified,
   `scripts/` untracked (`scripts/harden_vps.sh`).
8. **Crocbot X is still a working name.** Rename before release
   (trademark) is flagged in README, CREW.md, and BACKEND.md and
   is still open.

## Still needs founder's call

- [ ] Approve this cut list (6 removed + 7 hidden removed, 6 kept).
  Only then does anyone edit `db.py` / the seed.
- [ ] Confirm the YouTube Titles + Inbox cuts — both have a real
  founder-adjacent use (creator titles; message triage), cut here
  because neither is a Gundam X lab job. Say the word and either
  returns to the roster.
- [ ] Confirm David Todoist stays **removed**, not renamed to
  Founder Todoist (recommended: removed — no use exists to rename it to).
- [ ] Approve wiring pocketpal as the default engine
  (`CROCBOT_ENGINE=pocketpal`) and fixing the default model to
  `Qwen2.5-3B-Instruct-Q4_K_M`.
- [ ] Approve fixing the PocketPal availability probe (mismatch 3)
  so the engine is not reported dead when chat works.
- [ ] Decide the Grok key question: no key today, so no heavy-lift
  escalation exists. Leave Grok unwired (lab stays local-only)
  until the founder says otherwise.
- [ ] Decide the local-git gap (mismatch 7): pull `0ac40cf` / resolve
  the uncommitted README + `scripts/` — the earlier open question
  about the llamaxia-bridge git wiring is still unanswered and is
  separate from this roster.
- [ ] Rename Crocbot X before any release (open since Nov 16).

## Sources checked (Dec 6, 2026)

- `backend/app/db.py` — SEED_BOTS (12 named + 7 hidden), seed function
- `backend/app/agent/engines.py` — muse/xai/codex/pi/pocketpal/stub, PocketPalEngine, `get_engine`
- `backend/app/local_model.py` — `fit_check`, `fallback_reply`, `check(live=)`
- `backend/app/config.py` — `CROCBOT_ENGINE` default `muse`, `POCKETPAL_MODEL` default `Qwen2.5-0.5B-Instruct`
- `backend/app/models.py` — Grok registry, default `grok-4.7`
- `docs/BACKEND.md` — §4 roster, §5 guardrails/payguard, §6/§6.1 PocketPal + Tailscale, §6.4 Security Auditor, §7 missing pieces
- `docs/MACHINIST-ANATOMY.md` — fit-check + fallback, Razr 16 GB / VPS 8 GB
- `CREW.md` — one pilot, Codex loop, Pay disabled, creators paid first
- `~/workspace/llamaxia-bridge/judge-spec.md` — Judge v1, rule-based 11/11, uncertain = PASS
- `~/workspace/your_files/gundam-x-buddy-consultation-dec2.md` — Gundam X as forge/proof machine/pocket suit/proving ground; Crafter creator mech parked
- `~/workspace/your_files/gundam-x-v14-candidate-draft-dec2.md` — v1.4 candidate, DRAFT, not applied
- `~/workspace/goals/llamaxia/files/buddy-study-groups-nov21.md` — Jem5 roles and gates
- `git status` / `git log` in `~/workspace/crocbot-x/` — local `acdd841`, origin/main `0ac40cf`
