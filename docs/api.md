# API

Every endpoint of the backend (`api.py`). The access code is sent as the `X-Edge-Access` header. Without it, only runs the owner marked as public samples are visible, redacted; a private run answers exactly like a missing one (404 `{"error": "Run not found."}`; decision 0015). Field-level changes over time are in [api-changes.md](api-changes.md).

| Method | Path | Access code | What |
|---|---|---|---|
| `POST` | `/api/upload/principal`, `/api/upload/client` | yes | Upload a PDF or TXT (type, size and content checked). Returns `read: {pages, characters}`; a file with no readable text is refused with the reason. |
| `GET` | `/api/principal/documents` | yes | The seller documents every new run reads: file name, chunk count, when added. |
| `PUT` | `/api/principal/documents` | yes | Replace all seller documents with the files sent (multipart `files`). Checked and read first, then swapped in one transaction: old and new are never mixed. 409 while a run is active. Past runs keep the seller text they read. |
| `POST` | `/api/run` | yes | Start a run with named `upload_ids` and the entered name as `actor` (optional; recorded in the audit log). One run at a time, daily cap. |
| `GET` | `/api/runs` | no | Runs, newest first: all with the code, public samples only without it. Each with outcome, the outcome's short reason and its number of open items (null for runs without a stored outcome), start time, run time, claims verified and total, cross-check counts and evidence strength. |
| `GET` | `/api/runs/{run_id}` | public sample: no; otherwise yes | The run record: outcome and rule, need matrix, review, cross-check, research, open items, source links, evidence strength, reasons to go ahead or hold back, each agent's result, the final result (decision, changed outcome, Zoho), usage, memory, CRM mode and lead id. |
| `GET` | `/api/runs/{run_id}/progress` | as the run record | Light polling view: stages with status, start, end and duration; each agent's times and one-line result (`agent_times`); safe live events, including each Researcher step and each time a rule refused one (`events`; a Researcher event also has `action`, `item`, `direction`, `query`, `url`, `refused`, `reason` and `answer`, code-written only); current agent and tool; elapsed time; short findings so far. |
| `GET` | `/api/runs/{run_id}/errors` | yes | The run's errors: time, stage, agent, error type and a safe message only. |
| `GET` | `/api/runs/{run_id}/outreach` | public sample: no; otherwise yes | This run's outreach draft and the verified items it rests on. Each first-call question carries `item` (the open item's ids) and `changes` (the outcome change stored for that item in `could_change`: `if`, `outcome`, `rule`; empty when none is stored). |
| `POST` | `/api/runs/{run_id}/public` | yes | Mark the run as a public sample or private (`{"public": true}`). |
| `POST` | `/api/runs/{run_id}/approve`, `/reject` | yes | Human decision, with reason and optional override; approve starts the Zoho login when CRM is on. |
| `POST` | `/api/runs/{run_id}/crm/connect` | yes | New Zoho login for an approved run whose push failed. |
| `POST` | `/api/runs/{run_id}/crm/skip` | yes | "Finish without sending" for an approved run (`{"actor", "reason"?}`); never at the same time as a push. With Zoho sending off, approval already finished the run, and that is returned (`already_finished`). |
| `GET` | `/api/runs/{run_id}/crm/preview` | yes | The exact Lead fields Zoho would receive now, from the same code as the push. Nothing is sent. |
| `GET` | `/api/crm/zoho/callback` | — | OAuth return from Zoho; pushes the lead once, then revokes the token. Always returns to `/runs/{run_id}/decision?crm=` plus `pushed`, `failed`, `cancelled`, `india_only`, `not_waiting` or `expired` (`CRM_RETURN_PATH` in `api.py`); an unknown or reused sign-in goes to `/?crm=invalid_state`. |
| `GET` | `/api/audit` | no | Run, outcome, research, cross-check, decision and CRM events across runs, each with its `source` (person, agent, system or zoho), newest first (`?limit=1..500`, default 100): all with the code, public samples only without it, approver names redacted. |
| `POST` | `/api/access/verify` | — | Check an access code (rate limited). While a network is paused after wrong codes, every protected route answers 429 `{"blocked": true, "retry_after_seconds"}` with a `Retry-After` header. |
| `GET` | `/api/access/proxy-info` | yes | Owner-only diagnostic: the `X-Forwarded-For` chain this server received (entry count; per entry its position, `from_right`, public or private, and a masked address) and which entry the wrong-code limit uses now. Never full addresses or other headers; not logged, stored or cached. Visitors get the normal 401. |
| `GET` | `/api/check/principal` | no | Whether principal documents are indexed (a count only). |
| `GET` | `/api/status/{org}` | public sample: no; otherwise yes | Older: the org's latest run. |
| `GET` | `/api/outreach/{org}`, `/api/download/{file}` | yes | Older: outreach of the org's latest run; stored run files (the error log download returns safe fields only). |
| `GET` | `/healthz`, `/api/healthz`, `/api/version`, `/api/health` | no | Health (database included) and version. `/api/health` names the company being analysed only with the code. |
