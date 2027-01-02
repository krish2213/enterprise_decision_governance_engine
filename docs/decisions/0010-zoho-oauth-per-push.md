# 0010 — Zoho CRM push through a per-push OAuth login (India)

**Date:** 2026-12-22 (Phase D, `zoho-oauth-india`). The push itself, its scopes and the mock adapter were replaced by decision 0023.

**Decision.** After a human approves a run, with `EDGE_CRM_MODE=zoho` the workflow waits at a `crm` step (a second LangGraph interrupt) and the run is `approved`. The API returns a Zoho login link (`accounts.zoho.in`, `access_type=online`). The callback consumes a single-use state, refuses non-India logins, exchanges the code for one access token, reads the Zoho user (the verified approver), upserts the lead by company, revokes the token, and resumes the workflow with the result only. `EDGE_CRM_MODE=off` (default) records approvals and pushes nothing.

**Choices and alternatives.**
- **State: random and stored hashed in the database**, not an HMAC-signed state. Single use needs a database record anyway; a 256-bit random value stored only as its SHA-256 is unguessable, needs no extra secret, and is consumed with one conditional `UPDATE`.
- **The token never enters the workflow.** The push runs in the callback request; only the result (with token keys stripped) resumes the graph, so neither the checkpoint nor the database holds a token. A test scans the SQLite file for a planted token.
- **Retry by looping.** A failed push records `crm_push` with the error and returns to the login wait, so the approver can retry with `POST /api/runs/{id}/crm/connect`. A cancelled, non-India or expired login does not change the run.
- **Custom fields behind a switch** (`ZOHO_CUSTOM_FIELDS=on`). Checking that they exist would need the fields-settings scope; the Description always carries score, verdict and run id.
- **India only, as one constant.** `ZOHO_REGION` was removed: one region is tested; another is one constant away.
- **Mock removed from runtime.** `EDGE_CRM_MODE=mock` is now an error; the mock adapter stays as a test fake (decision 0006).

**Identity.** The `decisions` row keeps the typed name (self-declared). The `crm_push` audit entry names the Zoho user's email as the actor and keeps the typed name as `self_declared_actor`. A reject has no Zoho login.

**Not verified.** Endpoints, scopes, callback parameters and whether revoke accepts an access token were written from memory of Zoho's docs and are tested with fakes only (BLOCKERS B6). The first real push is in Phase G. The callback does not need the access code (it is protected by the single-use state); `connect` and approve get the access code in Phase E.
