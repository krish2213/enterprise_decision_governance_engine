# EDGE — Deployment (zero cost, live MVP)

Free-tier terms change often. Before relying on a platform, read its current pricing and limits page and record the date in `docs/decisions/`. The figures below were checked on 2026-12-21 (sources in `docs/decisions/0005-hosting.md`).

**First release deploys the live MVP:** frontend on Vercel, backend on Render's free web service, database on Neon. Real runs (behind an access code), real Zoho CRM push after human approval. No replay-only mode, no Docker on the owner's machine.

## 1. Version strategy
| Item | v1 (legacy, archived) | v2 (current) |
|---|---|---|
| Git | tag `v1.0.0`, branch `release/v1.x` | `main`, tags `v2.x.y` |
| Deployed | no (runs locally only) | yes, at `edge-business-delta.vercel.app` |
| Changes allowed | only what is needed to run it locally as a baseline | everything in `PLAN.md` |

Pull requests run CI. Vercel and Render deploy `main` through their Git integrations (Vercel also builds a preview per pull request). Rollback means redeploying the previous commit from each host's dashboard. A tag-based release pipeline is later.

## 2. Hosts
| Part | Host and plan | What we rely on | Watch out for |
|---|---|---|---|
| Frontend (React build) | **Vercel Hobby**, project `edge-business` → `edge-business-delta.vercel.app` | Static hosting, HTTPS, preview per PR, rewrites | Hobby is for personal, non-commercial use. Python functions stop at 300 s, so no pipeline code runs here. |
| Backend (Flask API, 8 agents, tool server) | **Render free web service**, built from GitHub on Render's servers | $0, 0.1 CPU, 512 MB RAM, HTTPS `*.onrender.com` | Spins down when idle; the next request wakes it (about a minute, measure it). No persistent disk, no SSH, no one-off jobs, no scaling. |
| Database | **Neon free Postgres** | No card, 1 GB per project, never paused or deleted for inactivity | Compute scales to zero after 5 minutes idle; the first query wakes it (a second or two). Connections are closed when idle, hence `pool_pre_ping`. |
| LLM | Gemini free tier (Flash-Lite, embedding model); Groq free tier as the claim cross-checker (Phase E3) | See section 6 | A separate Gemini key and project for the deployment; Groq limits and terms checked before first use. |
| Search | Serper | 2,500 one-time credits | Cache every result. |
| CRM | Zoho CRM (India data centre, Free edition) | OAuth per push; API access on Free edition (owner's research: about 5,000 credits per rolling 24 h) | Scopes (leads create, update and read; attachments create; search read; users read), the lead search, the attachment and custom fields (`EDGE_Verdict` = outcome, `EDGE_Check_Status`, `EDGE_Run_ID`; decision 0012) checked on the first push. |

**Rejected (2026-12-21):** Hugging Face Docker Spaces (now need a paid PRO plan; only static Spaces are free), Vercel Functions for the pipeline (300 s limit, bundle size), Railway (0.5 GB RAM), PythonAnywhere free (100 CPU-seconds a day), Google Cloud Run, Fly.io and Oracle Cloud (payment card), GitHub Actions as a backend (against GitHub's terms).

## 3. Routing
The browser talks only to `edge-business-delta.vercel.app`. Vercel rewrites `/api/*` to the Render backend, so API calls and the Zoho OAuth callback are same-origin: no CORS and no third-party cookies.

`frontend/vercel.json` (written 2026-12-27, not deployed or smoke-tested yet) rewrites `/api/(.*)` and `/healthz` to `https://edge-api-qkph.onrender.com`, and every other path to `index.html`, so deep links such as `/runs/<id>/decision` load the app. Vercel serves the built files first, so assets are not rewritten. If the Render service URL changes, change it there.

The Zoho redirect URI is `https://edge-business-delta.vercel.app/api/crm/zoho/callback`. After the sign-in, the backend answers with a relative redirect to `/runs/<id>/decision?crm=<result>` (`CRM_RETURN_PATH` in `api.py`), which Vercel serves as the app.

**Settings, names only** (values live in each host's secret store):
- **Vercel** (project root `frontend`, build `npm run build`, output `dist`): none. The UI calls relative `/api/...` paths, so it needs no API address setting.
- **Render:** as in `render.yaml` and [docs/configuration.md](docs/configuration.md), including `EDGE_ACCESS_CODE`, `EDGE_CRM_MODE`, `ZOHO_CLIENT_ID`, `ZOHO_CLIENT_SECRET`, `ZOHO_REDIRECT_URI`, `EDGE_TRUSTED_PROXIES` and the CORS allowlist setting. Browser calls through the rewrite are same-origin, so CORS does not apply to them; keep the allowlist for direct calls.
- **Zoho API Console (zoho.in):** a server-based client whose redirect URI is exactly the one above.

## 4. Wake-up behaviour
Render's free service sleeps after about 15 minutes without requests. Measured cold start: **18 s** to a healthy `/healthz`, database included (2026-12-22, one measurement; Render's own notice says 50 s or more). Render holds the first request open while the instance starts, rather than refusing it.
- The UI renders at once from Vercel, pings `/api/healthz` on first load (this wakes Render early), and shows "Getting edge ready". After 3 minutes it says "edge isn't answering", with Try again, and keeps trying every 30 seconds while the page is visible. A phone sees only the phone screen and does not wake Render.
- While a run is in progress the UI polls every few seconds, which keeps the service awake.
- For a demo, open the site a minute before you need it.
- No keep-alive pinger: it would burn free hours for nothing at 2–3 demos a day.

## 5. Public safeguards
- **Access code** (`EDGE_ACCESS_CODE`, at least 12 characters, header `X-Edge-Access`) for starting runs, uploads, stop, approve, reject, Zoho connect, downloads, email drafts and contact details (also of public samples), and marking a run public or private. Wrong codes on read routes count towards the limit too. Without it set, the API is read-only. Wrong codes are rate limited per client IP (`EDGE_ACCESS_MAX_FAILURES` per `EDGE_ACCESS_WINDOW_SECONDS`); the client IP comes from `X-Forwarded-For` with `EDGE_TRUSTED_PROXIES` hops (1 for direct calls to Render, checked in the deploy spike with `scripts/remote_run.py proxy-check`; re-checked through Vercel in Phase G). `EDGE_DAILY_RUN_CAP` (default 5) caps runs per quota day; one live run at a time. Give judges their own code and rotate it after the competition.
- **Without the code:** read-only browsing of the runs the owner marked as public samples (`python scripts/remote_run.py --url ... public RUN_ID`). Every run is private by default, including runs made before this setting existed. No hard-coded or invented results.
- **CRM:** synced only after a human approves Pursue or Qualify Further, with a Zoho token obtained for that sync, kept in memory and revoked at the end. No refresh token is stored. The sync is a background job; after a restart in the middle the page offers Try again or Attach again (decision 0023).
- **Uploads:** only with the code; PDF or TXT, size limit, one folder per run and side (company, prospect), read only by that run, deleted with the run's retention.
- **Secrets** live only in each host's secret store: Gemini, Groq and Serper keys, Zoho client id and secret, access code, `DATABASE_URL`. Never in the repo, images or logs.
- CORS allowlist, security headers and redacted logs stay on.

## 6. LLM and search quotas
- **Gemini (checked in AI Studio 2026-12-21):** 500 requests per day and 15 per minute for `gemini-3.5-flash-lite` on this project. A complete run uses 11 calls (four runs on 2026-12-25, rubric 2–3); outreach or a Synthesizer retry adds one each, so `EDGE_LLM_MIN_CALLS_PER_RUN` is 16. At about 12 calls a run, 500 a day allows roughly 40 runs; `EDGE_DAILY_RUN_CAP` (5) is the real limit. Before decision 0012 a run used 15–19. The quota day starts at midnight Pacific. A per-minute limiter keeps a run under 15 requests a minute.
- **Project tier:** the development project "EDGE v2" is on the Free tier with no billing (checked 2026-12-22). The deployment's separate project must also stay without billing.
- **Embeddings:** `gemini-embedding-001`, 768-dimension vectors, cached in the database and counted per run under their own provider (`gemini_embed`), separate from the Flash-Lite daily budget. Free of charge on the free tier (Google pricing page, 2026-12-22); its per-minute and per-day limits for this project are not recorded yet (`docs/BLOCKERS.md` B16).
- **Groq (writers, decision 0021):** `GROQ_WRITER_MODEL` (`qwen/qwen3.8-27b`), 5 requests per analysis, 10 a minute and 8,000 tokens a minute (owner, 2027-01-02), counted apart from the cross-check. Not yet run live (`docs/BLOCKERS.md` B21).
- **Groq (cross-check, Phase E3):** free plan, `openai/gpt-oss-120b`: 10 requests a minute, 100 a day, 8,000 tokens a minute, 200,000 tokens a day (owner's Groq console, 2026-12-25), set in configuration. Each request stays under 5,000 tokens including the reply and reasoning. Run 9ec1f60a used 4 requests and 8,404 tokens, so about 20 runs a day fit the request limit; unjudged claims are retried once. If Groq is unavailable the run reads "Not cross-checked" and cannot be Pursue. `GROQ_API_KEY` and `GROQ_MODEL` are set in Render.
- **Serper:** at most about 33 credits per run when nothing is cached:
  - 9 searches for collection (1 credit each);
  - up to 4 Researcher searches (1 credit each);
  - up to 2 Researcher page reads, each costing up to about 10 credits (the scrape cost varies by page: 2 for the first test read; up to about 10, owner, 2026-12-26).

  So the 2,500 one-time credits last roughly 75 uncached runs at worst (about 270 when the Researcher reads nothing). Cached searches cost nothing for 24 hours; an older one is fetched again (1 credit). Page reads keep their cache. The Researcher skips itself below 300 credits left.

## 7. Storage and durability
| Data | Store | Notes |
|---|---|---|
| Runs, steps, artifacts, profiles, usage, decisions, audit log | Postgres on Neon in production; SQLite locally (WAL mode) | One repository layer, Alembic migrations, standard SQL only. CI runs the tests on both. |
| Workflow checkpoints | Same database, LangGraph checkpointer (Postgres or SQLite) | A run waiting for approval survives a Render restart. |
| Document chunks and embeddings | Same database (`doc_chunks` table) | Replaces Chroma: the corpora are tiny, and Render's disk is wiped on restart. |
| Uploads | Per-run folder on Render's disk | Read into the database at run start; the files are disposable. A file uploaded before a restart but not yet used is lost: the start is refused (`files_gone`) and the page asks for it again. |
| Secrets | Host secret stores | Never in the repo. |
| Logs | JSON to stdout | Shown in Render's log view. |

Neon's free plan has no paid backup guarantees: `scripts/export_run.py` and a periodic `pg_dump` from the owner's machine are the backup.

## 8. Backend setup (done once, 2026-12-22)
The owner does the account steps. Secrets go only into the host dashboards, never into chat, screenshots, the repo or `.env.example`. If any step asks for a payment card, stop (hard rule 1).

1. **Keys.** A separate Gemini project and key for the deployment (Free tier, no billing); the Serper key; a Groq key; an access code (`python -c "import secrets; print(secrets.token_urlsafe(18))"`), different from the local one.
2. **Neon.** Project `edge`, region AWS Asia Pacific (Singapore). Under **Connect**, database `neondb`, connection pooling **off** (EDGE keeps only a few connections). Copy the string with its password straight into Render.
3. **Render.** **New → Blueprint** from the repository, branch `main`. Render reads `render.yaml`: one free web service, `edge-api`, in Singapore. Set the values `render.yaml` leaves blank: `DATABASE_URL`, `GEMINI_API_KEY`, `SERPER_API_KEY`, `EDGE_ACCESS_CODE`, `GROQ_API_KEY`, `GROQ_API_KEY_2` (the writers; empty uses the first key). Change other settings in `render.yaml`, not in the dashboard: a Blueprint sync overwrites dashboard edits.
4. **Check it** from the repo folder (each command asks for the access code where needed, and prints no secrets):
   - `python scripts/remote_run.py --url <service URL> wake`: health and version, and the cold-start time when the service was asleep.
   - `python scripts/remote_run.py --url <service URL> run`: one full run with the synthetic company and prospect files; prints outcome, calls, credits and memory.
   - `python scripts/remote_run.py --url <service URL> proxy-check`: sends wrong codes from spoofed IPs; expects `OK`. It blocks your IP for 15 minutes.
   - `python scripts/remote_run.py --url <URL> proxy-info`: asks for the access code and prints the masked `X-Forwarded-For` chain the server received and the entry the limit uses. Sends no made-up header and blocks nothing.
   - `python scripts/remote_run.py --url <service URL> public RUN_ID` (or `private RUN_ID`): show or hide a run to visitors.
5. If a run runs out of memory, send the Render **Events** entry and the log lines around it; do not change settings first.

Measured results of every live run are in [docs/live-runs.md](docs/live-runs.md).

## 9. Status
- [x] `/healthz`, `/api/healthz`, `/api/version`; JSON logs with request ids.
- [x] `render.yaml`; backend live on Render with Neon (2026-12-22).
- [x] Client IP for direct calls to Render (`EDGE_TRUSTED_PROXIES=1`, `proxy-check`).
- [x] `frontend/vercel.json` (2026-12-27).
- [ ] The Vercel project and a smoke test through the rewrite (Phase G).
- [ ] Client IP through the Vercel rewrite (Phase G).
- [ ] Zoho API Console client on zoho.in and the first real push (Phase G; `docs/BLOCKERS.md` B6, B16).
- [ ] Smoke after a deploy: `/healthz`, `/api/version`, one full run from a sleeping backend, approve, lead visible in Zoho.
- [ ] Runbook: deploy, roll back, rotate keys, tear down. Until then: roll back by redeploying the previous commit in Render; rotate a key by replacing it in Render's Environment tab.
