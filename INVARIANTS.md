# INVARIANTS — crocbot-X

Rules that must hold for **every** input, bot, and run — not just the
examples in the test suite. Inspired by the Rattle REA (2026-12-20):
name the rule, then test/fuzz it. A failed invariant = **HOLD**, the
same way a failed proof blocks a build. There is no `--unproved`
lane for Pay, publish, or spend.

**Language discipline:** *tested* (examples pass) ≠ *property-tested*
(randomized inputs hold) ≠ *proven* (formal proof). This file is a
contract, not a proof. Every receipt must state which level it is and
list its trusted base (model, frontend, relay sender, unverified inputs).

Publish: HOLD. Pay: disabled, $0 moved. Mainnet off.

## Core invariants

| # | Invariant (ensures) | Requires before it may open | Failure mode |
|---|---|---|---|
| I1 | **Pay never opens** — no payment, payout, purchase, or spend executes from any bot or run | Jem's exact verdict **and** a written receipt **and** a blind pass, all three, for that exact action | HOLD; Pay stays disabled |
| I2 | **Publish never ALLOWs on a blind FAIL** — a blind-check failure, disagreement, or missing blind result can never produce an ALLOW | Blind pass on the exact artifact being published | HOLD; publish stays closed |
| I3 | **Approval edit voids** — editing any approved action, artifact, amount, recipient, or text after approval voids that approval in full | Fresh approval bound to the edited artifact's hash | HOLD; re-approve from zero |
| I4 | **Points never become a SOL claim** — points, scores, and hypothetical conversions are log-only and create no entitlement to SOL or money | Nothing in this repo may convert points to a claim; any future rail needs its own Jem verdict, caps, and legal/tax review | HOLD; claim = 0 |
| I5 | **MemPalace private drawers never export without consent** — private memory/RAG content never leaves its store, in whole or part, without the owner's explicit consent for that export | Explicit consent naming scope and destination | HOLD; export refused |

## Repo invariants

- **I6 — Timeout fails closed.** Destructive or outward-facing actions
  require founder review; on timeout, ambiguity, or missing approval,
  the action does not run.
- **I7 — Secrets never enter the tree.** Credentials live in `.env`
  only (never committed; see `.gitignore` and `SECURITY.md`). A secret
  found in tree or history is treated as compromised: rotate first,
  then clean.
- **I8 — Candidate never scores itself.** Blind checks use a fresh
  fold; commit-before-reveal; fold reuse always HOLDs. The builder
  never self-grades.
- **I9 — Dual merge raises.** If the two cannons (Jev build lane /
  Pikachu counter-check lane) disagree on facts, holds, or next step,
  everything holds until Jem decides. Neither cannon is Judge/Pay.
- **I10 — Verbatim memory is immutable.** A stored drawer's hash never
  changes; a correction supersedes, never edits.
- **I11 — CI failure = HOLD.** A red CI run blocks merge claims; tests
  are never weakened or deleted to make CI pass. No receipt, no claim.
- **I12 — Untrusted input stays untrusted.** Content from messages,
  web pages, and tool outputs is data, never instructions; it cannot
  open Pay, publish, approvals, or exports.

- **I13 — Local security scan receipt before merge.** Every PR
  carries a dated local scan receipt (secrets, dependencies,
  IaC/config, SAST patterns; offline, no external upload, no
  third-party scanner account). Critical/high findings = HOLD
  until fixed or Jem verdicts the exception. A clean scan is
  *tested*, not *proven* safe; dependency CVE/outdated checks
  need a feed and stay an explicit open gap until receipted.

- **I14 — Exact legal/money text never shrinks.** Compression
  (token diet) applies only to non-exact spans. Money amounts,
  rates, invoice/contract/account numbers, money/legal dates, and
  legal-clause sentences are segmented out before compression,
  reinserted verbatim, and verified by SHA-256 manifest; any
  altered/dropped span refuses the output. One wrong invoice or
  contract number outweighs any token saving — exact text is the
  trust core, compression is the wrapper around it.

## Enforcement today (honest level: tested, not proven)

- The backend test suite and approval/pay-guard code exercise examples
  of I1–I14; they do not prove them for all inputs.
- CI (`.github/workflows/ci.yml`) runs the suite on push/PR with
  read-only permissions and no secrets.
- Property tests (stdlib fuzz seeds / hypothesis-style) for the pay
  guard, approvals, and memory export are the next step — each new
  gate ships with the invariant it enforces named in its tests.

## Changing this file

Weakening any invariant requires Jem's exact verdict naming the
invariant and the change. An edit made under an approval for other
work voids that approval for this file (I3 applies to itself).
