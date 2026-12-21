# 0006 — Live public mode with an access code; real Zoho CRM via per-push OAuth

**Date:** 2026-12-21 (owner decision).

**Decision.**
- The deployed site runs **real** analyses. No replay-only mode and no hard-coded results.
- Protected by an access code (`EDGE_ACCESS_CODE`, compared in constant time): starting a run, uploads, principal setup, approve, reject and Zoho connect. Wrong-code attempts are rate limited per IP; `EDGE_DAILY_RUN_CAP` caps runs per day; one run at a time.
- Without the code, visitors browse **real past runs** read-only (redacted, quotes only, no long document text).
- **CRM:** after a human approves, the approver signs in to Zoho (India data centre, `accounts.zoho.in`). The app requests the smallest Leads scope with online access, pushes one lead, then revokes the token. The OAuth `state` is signed, single-use and expires after 10 minutes. No refresh token is stored. Accounts outside India get a clear message; the region stays configurable.
- The mock CRM adapter remains only as a test fake.

**Why.** The owner demos the product 2–3 times a day and wants it connected end to end; a replay would not show the product working. The access code protects the free LLM quota and the CRM, and keeps uploads away from anonymous visitors.

**Facts relied on.** Zoho CRM Free edition (up to 3 users) includes API access, about 5,000 credits per rolling 24 hours (owner's research of Zoho's pages, 2026-12-21). Unverified until the first live push: exact scopes for upsert, whether Free edition allows the `EDGE_*` custom fields, and Zoho's handling of outside accounts (not needed: India and the owner's own account for now).

**Alternatives rejected.** Replay-only public mode (does not show the product working). Fixed server-side Zoho credentials with a stored refresh token (a long-lived secret on a public server, and every push lands in one CRM). Visitors pasting Zoho credentials into a form (unsafe and unprofessional).
