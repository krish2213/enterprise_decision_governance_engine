# EDGE — Versioning and Deployment (zero cost, live MVP)

Free-tier terms change often. Before relying on a platform, read its current pricing and limits page and record the date in `docs/decisions/`. The figures below were checked on 2026-12-21 (sources in `docs/decisions/0005-hosting.md`).

**First release deploys the live MVP:** frontend on Vercel, backend on Render's free web service, database on Neon. Real runs (behind an access code), real Zoho CRM push after human approval. No replay-only mode, no Docker on the owner's machine.

## 1. Version strategy
| Item | v1 (legacy, archived) | v2 (current) |
|---|---|---|
| Git | tag `v1.0.0`, branch `release/v1.x` | `main`, tags `v2.x.y` |
| Deployed | no (runs locally only) | yes, at `edge-business.vercel.app` |
| Changes allowed | only what is needed to run it locally as a baseline | everything in `PLAN.md` |

Pull requests run CI. Vercel and Render deploy `main` through their Git integrations (Vercel also builds a preview per pull request). Rollback means redeploying the previous commit from each host's dashboard. A tag-based release pipeline is later.

## 2. Hosts
| Part | Host and plan | What we rely on | Watch out for |
|---|---|---|---|
| Frontend (React build) | **Vercel Hobby**, project `edge-business` → `edge-business.vercel.app` | Static hosting, HTTPS, preview per PR, rewrites | Hobby is for personal, non-commercial use. Python functions stop at 300 s, so no pipeline code runs here. |
| Backend (Flask API, 7 agents, tool server) | **Render free web service**, built from GitHub on Render's servers | $0, 0.1 CPU, 512 MB RAM, HTTPS `*.onrender.com` | Spins down when idle; the next request wakes it (about a minute, measure it). No persistent disk, no SSH, no one-off jobs, no scaling. Card at the final deploy click not yet checked. |
| Database | **Neon free Postgres** | No card, 1 GB per project, never paused or deleted for inactivity | Compute scales to zero after 5 minutes idle; the first query wakes it (a second or two). Connections are closed when idle, hence `pool_pre_ping`. |
| LLM | Gemini free tier (Flash-Lite, embedding model) | See section 6 | A separate key and project for the deployment. |
| Search | Serper | 2,500 one-time credits | Cache every result. |
| CRM | Zoho CRM (India data centre, Free edition) | OAuth per push; API access on Free edition (owner's research: about 5,000 credits per rolling 24 h) | Scopes for upsert and custom fields checked on the first push. |

**Rejected (2026-12-21):** Hugging Face Docker Spaces (now need a paid PRO plan; only static Spaces are free), Vercel Functions for the pipeline (300 s limit, bundle size), Railway (0.5 GB RAM), PythonAnywhere free (100 CPU-seconds a day), Google Cloud Run, Fly.io and Oracle Cloud (payment card), GitHub Actions as a backend (against GitHub's terms).

## 3. Routing
The browser talks only to `edge-business.vercel.app`. Vercel rewrites `/api/*` to the Render backend, so API calls and the Zoho OAuth callback are same-origin: no CORS and no third-party cookies.

`frontend/vercel.json` (created in Phase G; verify with a smoke test):
```
{
  "rewrites": [
    { "source": "/api/(.*)", "destination": "https://<render-service>.onrender.com/api/$1" },
    { "source": "/(.*)",     "destination": "/index.html" }
  ]
}
```
The Zoho redirect URI is `https://edge-business.vercel.app/api/crm/zoho/callback`.

## 4. Wake-up behaviour
Render's free service sleeps when idle, and the first request after that takes about a minute.
- The UI renders at once from Vercel, pings `/healthz` on first load (this wakes Render early), and shows a calm "Starting the analysis engine" strip with elapsed time and a skeleton of the page. Actions stay disabled, with the reason, until the backend answers.
- While a run is in progress the UI polls every few seconds, which keeps the service awake.
- For a demo, open the site a minute before you need it.
- No keep-alive pinger: it would burn free hours for nothing at 2–3 demos a day.

## 5. Public safeguards
- **Access code** (`EDGE_ACCESS_CODE`, at least 12 characters, header `X-Edge-Access`) for starting runs, uploads, principal setup, approve, reject, Zoho connect, downloads and outreach. Without it set, the API is read-only. Wrong codes are rate limited per client IP (`EDGE_ACCESS_MAX_FAILURES` per `EDGE_ACCESS_WINDOW_SECONDS`); the client IP comes from `X-Forwarded-For` with `EDGE_TRUSTED_PROXIES` hops (1 for direct calls to Render, checked in the deploy spike with `scripts/remote_run.py proxy-check`; re-checked through Vercel in Phase G). `EDGE_DAILY_RUN_CAP` (default 5) caps runs per quota day; one live run at a time. Give judges their own code and rotate it after the competition.
- **Without the code:** read-only browsing of real past runs. No hard-coded or invented results.
- **CRM:** pushed only after a human approves, with a Zoho token obtained for that push and revoked straight after. No refresh token is stored.
- **Uploads:** only with the code; PDF or TXT, size limit, per-run folder, deleted with the run's retention.
- **Data:** public or synthetic documents only. On the free tier Google may use inputs and outputs to improve its products, and humans may review them. The form says so.
- **Secrets** live only in each host's secret store: Gemini and Serper keys, Zoho client id and secret, access code, `DATABASE_URL`. Never in the repo, images or logs.
- CORS allowlist, security headers and redacted logs stay on.

## 6. LLM and search quotas
- **Gemini (checked in AI Studio 2026-12-21):** 500 requests per day and 15 per minute for `gemini-3.5-flash-lite` on this project. One complete run measured 19 calls (run 2d376f15), so about 25 runs a day at most; demos use 2–3. Phase E2 adds calls (estimate 22–25 per run, so about 20 runs a day); re-measure after E2 and update this line. The quota day starts at midnight Pacific. A per-minute limiter keeps a run under 15 requests a minute.
- **Project tier:** the development project "EDGE v2" is on the Free tier with no billing (checked 2026-12-22). The deployment's separate project must also stay without billing.
- **Embeddings:** `gemini-embedding-001`, 768-dimension vectors, cached in the database and counted per run under their own provider (`gemini_embed`), separate from the Flash-Lite daily budget. Free of charge on the free tier (Google pricing page, 2026-12-22); its per-minute and per-day limits for this project are not recorded yet (`docs/BLOCKERS.md` B16).
- **Serper:** about 9 searches per run when nothing is cached, so the 2,500 one-time credits last roughly 270 uncached runs.
- Free-tier data use: synthetic or public documents only.

## 7. Storage and durability
| Data | Store | Notes |
|---|---|---|
| Runs, steps, artifacts, profiles, usage, decisions, audit log | Postgres on Neon in production; SQLite locally (WAL mode) | One repository layer, Alembic migrations, standard SQL only. CI runs the tests on both. |
| Workflow checkpoints | Same database, LangGraph checkpointer (Postgres or SQLite) | A run waiting for approval survives a Render restart. |
| Document chunks and embeddings | Same database (`chunks` table) | Replaces Chroma: the corpora are tiny, and Render's disk is wiped on restart. |
| Uploads | Per-run folder on Render's disk | Read into the database at run start; the files are disposable. |
| Secrets | Host secret stores | Never in the repo. |
| Logs | JSON to stdout | Shown in Render's log view. |

Neon's free plan has no paid backup guarantees: `scripts/export_run.py` and a periodic `pg_dump` from the owner's machine are the backup.

## 8. Checklist
- [x] `/healthz` and `/api/version`
- [x] Structured logs with request ids
- [ ] `render.yaml`, `frontend/vercel.json`
- [ ] Secrets set in Render and Vercel; Zoho API Console client registered on zoho.in
- [ ] Deploy spike (Phase E1): follow `docs/e1-deploy-spike.md`; each run stores its memory peak (`resources` in `GET /api/runs/{id}`)
- [ ] Smoke after every deploy: `/healthz`, `/api/version`, one full run, approve, lead visible in Zoho
- [ ] Runbook in `docs/`: deploy, roll back, rotate keys, tear down
- [ ] Decision notes with the dates limits were checked
