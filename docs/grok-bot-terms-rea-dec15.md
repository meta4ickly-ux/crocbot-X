# Grok Bot Terms REA → Crocbot X implementation
Dec 15, 2026. Sources: docs.grok.com pricing/FAQ/approvals/logging (read Dec 15), Grok Bot Terms summaries (Oct 31, 2026 update). Clean-room: clauses paraphrased, nothing copied.

## What their terms actually say
1. **You own every action.** Customer solely responsible for all agentic actions, intended or not; provider liable only for gross negligence/willful misconduct. Approvals are "aids only" and don't reverse completed actions.
2. **Human review required** before external comms, financial transactions, deletion, permission changes, production changes, legal commitments.
3. **Calls:** customer is caller of record, liable for TCPA/recording law, must indemnify provider; AI disclosure can't be disabled.
4. **Subscription:** auto-renews; cancel ≥24h before period end or next charge lands; no refund for remaining days; promo rolls to standard price ($15 → $30/mo, $300/yr); price changes next period; cancel where you bought (X/Google/Apple/web separate traps).
5. **Usage pool:** one shared weekly pool, opaque multiples ("4x"), no published numbers; overage = prepaid top-ups. Bot only on Premium+.
6. **Shared computer:** all Bots share one cloud machine, files, browser sessions, logins — explicitly NOT a security boundary between Bots.
7. **Approvals:** Allow once / Always allow / Deny; Ask-first beats Allow; auto-review is a second model, can be turned off below Enterprise; unattended approvals expire ~30 min.
8. **Audit:** audit log + Action Recording Enterprise-only, recording off by default, 90-day retention. Below Enterprise: chat transcript is all you have.
9. **Cloud storage required:** Legacy Privacy Mode unsupported. Model picked for you, no picker.

## Crocbot X implementation (take the move, invert the weak square)
| Their clause | Crocbot X rule |
|---|---|
| You own every action, approvals don't reverse | **Receipt before action:** every consequential action logs principal + scope + exact approval BEFORE it runs. No receipt, no run. (Codex Log + Judge) |
| Human review list | **Ask-first hard-coded:** send, publish, spend, delete, permission, production, legal — founder go on exact words. Cannot be turned off, any tier, forever. |
| Caller of record | Crocbot never calls as founder without disclosure + transcript receipt kept by founder. |
| Auto-renew / 24h cancel / no refund | **No subscription, $0 forever** (Red Check doctrine). If a paid lane ever exists: cancel in one tap where bought, prorated refund, promo price locked in writing. |
| Opaque weekly pool | **Published numbers:** every lane shows its cap (runs/day, $ cap, token cap) before it runs. No "4x" mystery math. |
| Shared computer, no boundary | **Lanes are boundaries:** Jem5 five lanes, separate scopes; kids/private/secrets never in a shared lane. Rogue = kill-switch. |
| Always allow rules | Allow-once default. Always-allow only narrow, named, revocable, logged; never for send/spend/delete. |
| Audit Enterprise-only | **Audit for everyone, on by default:** action log is the product (Open Loop proof). Retention founder's call, export anytime. |
| Cloud-only, model picked for you | **Local-first:** Qwen offline lane, founder picks model seats (maxxEFF). Cloud is a lane, not the house. |

## Verdict
Their terms protect the provider and rent you the crew. Crocbot X inverts both: founder owns the log, the caps are printed, approvals can't be disabled, audit is free, price is $0. Same moves — plugs into tools, returns finished work, learns how you work — solid foundation first, no weak squares.
Status: local only. No push/publish without founder go. Rename Crocbot X before any release.
