# Security — crocbot-X

One pilot. Pay disabled, $0 moved, mainnet off. The rules that must
never break live in [`INVARIANTS.md`](INVARIANTS.md); this file is how
to report a problem and how secrets are handled.

## Reporting a vulnerability

Report privately to the founder via GitHub Security Advisories
(repo → Security → "Report a vulnerability"). Do **not** open a public
issue with exploit details, credentials, or private data. No response
-time SLA is promised; a report is acknowledged when the founder sees
it, and fixes land only with a receipt (test or dated log).

Supported version: `main` only. There are no released versions yet,
and the project name is a working name — rename before release.

## Secrets

- Never commit secrets. Real credentials live in `.env` only, which
  `.gitignore` excludes (`.env.*` too; `.env.example` with placeholder
  values is the only exception).
- Never put a secret in a PR, issue, commit message, log, or test
  fixture. CI runs with read-only permissions and no secrets.
- A secret found in the tree or history is treated as compromised:
  rotate/revoke it first, then clean history. Deleting the file alone
  does not un-leak it.
- `.gitignore` prevents new accidental commits; it does not purge
  anything already tracked or already in history. A secret scan of
  tree + history is required before this repo is promoted or linked
  as release-ready.

## Safety holds (summary; INVARIANTS.md governs)

- Pay never opens without Jem's exact verdict + receipt + blind pass.
- Publish never ALLOWs on a blind FAIL.
- Editing an approved action voids the approval.
- Points never become a SOL or money claim.
- Private memory never exports without the owner's explicit consent.
- Destructive/outward actions need founder review; timeout fails closed.
- Creators paid and credited first.
