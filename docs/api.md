# API

Every endpoint of the backend (`api.py`). The access code is sent as the `X-Edge-Access` header. Without it, only runs the owner marked as public samples are visible, redacted; a private run answers exactly like a missing one (404 `{"error": "Run not found."}`; decision 0015). Field-level changes over time are in [api-changes.md](api-changes.md).

| Method | Path | Access code | What |
|---|---|---|---|
| `POST` | `/api/upload/principal`, `/api/upload/client` | yes | Upload a PDF or TXT (type, size and content checked). Returns `read: {pages, characters}`; a file with no readable text is refused with the reason. |
| `POST` | `/api/run` | yes | Start a run with named `upload_ids` (one run at a time, daily cap). |
| `GET` | `/api/runs` | no | Runs, newest first: all with the code, public samples only without it. Each with outcome, start time, run time, claims verified and total, cross-check counts and evidence strength. |
| `GET` | `/api/runs/{run_id}` | public sample: no; otherwise yes | The run record: outcome and rule, need matrix, review, cross-check, research, open items, source links, evidence strength, usage, memory, CRM mode and lead id. |
| `GET` | `/api/runs/{run_id}/progress` | as the run record | Light polling view: stages with status, start and duration; current agent and tool; each agent's first start; elapsed time; short findings so far. |
| `GET` | `/api/runs/{run_id}/errors` | yes | The run's errors: time, stage, agent, error type and a safe message only. |
| `GET` | `/api/runs/{run_id}/outreach` | public sample: no; otherwise yes | This run's outreach draft and the verified items it rests on. |
| `POST` | `/api/runs/{run_id}/public` | yes | Mark the run as a public sample or private (`{"public": true}`). |
| `POST` | `/api/runs/{run_id}/approve`, `/reject` | yes | Human decision, with reason and optional override; approve starts the Zoho login when CRM is on. |
| `POST` | `/api/runs/{run_id}/crm/connect` | yes | New Zoho login for an approved run whose push failed. |
| `GET` | `/api/crm/zoho/callback` | — | OAuth return from Zoho; pushes the lead once, then revokes the token. |
| `GET` | `/api/audit` | no | Decisions and CRM events across runs, newest first (`?limit=1..500`, default 100): all with the code, public samples only without it, approver names redacted. |
| `POST` | `/api/access/verify` | — | Check an access code (rate limited). |
| `GET` | `/api/check/principal` | no | Whether principal documents are indexed (a count only). |
| `GET` | `/api/status/{org}` | public sample: no; otherwise yes | Older: the org's latest run. |
| `GET` | `/api/outreach/{org}`, `/api/download/{file}` | yes | Older: outreach of the org's latest run; stored run files (the error log download returns safe fields only). |
| `GET` | `/healthz`, `/api/healthz`, `/api/version`, `/api/health` | no | Health (database included) and version. `/api/health` names the company being analysed only with the code. |
