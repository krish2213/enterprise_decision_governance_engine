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
| LLM | Gemini free tier (Flash-Lite, embedding model); Groq free tier as the claim cross-checker (Phase E3) | See section 6 | A separate Gemini key and project for the deployment; Groq limits and terms checked before first use. |
| Search | Serper | 2,500 one-time credits | Cache every result. |
| CRM | Zoho CRM (India data centre, Free edition) | OAuth per push; API access on Free edition (owner's research: about 5,000 credits per rolling 24 h) | Scopes for upsert and custom fields (`EDGE_Verdict` = outcome, `EDGE_Check_Status`, `EDGE_Run_ID`; decision 0012) checked on the first push. |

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
Render's free service sleeps after about 15 minutes without requests. Measured cold start: **18 s** to a healthy `/healthz`, database included (2026-12-22, one measurement; Render's own notice says 50 s or more). Render holds the first request open while the instance starts, rather than refusing it.
- The UI renders at once from Vercel, pings `/healthz` on first load (this wakes Render early), and shows a calm "Starting the analysis engine" strip with elapsed time and a skeleton of the page. Actions stay disabled, with the reason, until the backend answers.
- While a run is in progress the UI polls every few seconds, which keeps the service awake.
- For a demo, open the site a minute before you need it.
- No keep-alive pinger: it would burn free hours for nothing at 2–3 demos a day.

## 5. Public safeguards
- **Access code** (`EDGE_ACCESS_CODE`, at least 12 characters, header `X-Edge-Access`) for starting runs, uploads, principal setup, approve, reject, Zoho connect, downloads, outreach of private runs, and marking a run public or private. Wrong codes on read routes count towards the limit too. Without it set, the API is read-only. Wrong codes are rate limited per client IP (`EDGE_ACCESS_MAX_FAILURES` per `EDGE_ACCESS_WINDOW_SECONDS`); the client IP comes from `X-Forwarded-For` with `EDGE_TRUSTED_PROXIES` hops (1 for direct calls to Render, checked in the deploy spike with `scripts/remote_run.py proxy-check`; re-checked through Vercel in Phase G). `EDGE_DAILY_RUN_CAP` (default 5) caps runs per quota day; one live run at a time. Give judges their own code and rotate it after the competition.
- **Without the code:** read-only browsing of the runs the owner marked as public samples (`python scripts/remote_run.py --url ... public RUN_ID`). Every run is private by default, including runs made before this setting existed. No hard-coded or invented results.
- **CRM:** pushed only after a human approves, with a Zoho token obtained for that push and revoked straight after. No refresh token is stored.
- **Uploads:** only with the code; PDF or TXT, size limit, per-run folder, deleted with the run's retention.
- **Secrets** live only in each host's secret store: Gemini, Groq and Serper keys, Zoho client id and secret, access code, `DATABASE_URL`. Never in the repo, images or logs.
- CORS allowlist, security headers and redacted logs stay on.

## 6. LLM and search quotas
- **Gemini (checked in AI Studio 2026-12-21):** 500 requests per day and 15 per minute for `gemini-3.5-flash-lite` on this project. A complete run uses 11 calls (four runs on 2026-12-25, rubric 2–3); outreach or a Synthesizer retry adds one each, so `EDGE_LLM_MIN_CALLS_PER_RUN` is 16. At about 12 calls a run, 500 a day allows roughly 40 runs; `EDGE_DAILY_RUN_CAP` (5) is the real limit. Before decision 0012 a run used 15–19. The quota day starts at midnight Pacific. A per-minute limiter keeps a run under 15 requests a minute.
- **Project tier:** the development project "EDGE v2" is on the Free tier with no billing (checked 2026-12-22). The deployment's separate project must also stay without billing.
- **Embeddings:** `gemini-embedding-001`, 768-dimension vectors, cached in the database and counted per run under their own provider (`gemini_embed`), separate from the Flash-Lite daily budget. Free of charge on the free tier (Google pricing page, 2026-12-22); its per-minute and per-day limits for this project are not recorded yet (`docs/BLOCKERS.md` B16).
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
- [x] Deploy spike (Phase E1): `docs/e1-deploy-spike.md`; results in section 9
- [ ] Smoke after every deploy: `/healthz`, `/api/version`, one full run, approve, lead visible in Zoho
- [ ] Runbook in `docs/`: deploy, roll back, rotate keys, tear down
- [ ] Decision notes with the dates limits were checked

## 9. Deploy spike results (Phase E1, 2026-12-22)
Render free web service (Singapore, 0.1 CPU, 512 MB) and Neon free Postgres (Singapore). One full run with synthetic inputs (FlameX Foods document, Burger King document), run `8293f485`, through `scripts/remote_run.py`. These are single measurements, not averages.

| Measure | Result |
|---|---|
| First build | 2 min 8 s |
| Cold start (`wake` after more than 15 min idle) | 18 s |
| Run wall time (start request to `awaiting_approval`) | 131 s |
| Gemini calls | 15 (Flash-Lite) + 2 embedding calls |
| Serper credits | 9 |
| Claims | 12 verified of 13 |
| Memory peak (container cgroup) | 469 MB of 512 (API process peak 327 MB, tool-server peak 307 MB; shared pages counted once in the container figure) |
| Result | `insufficient_evidence`: demand fit had no verified client claim, although the uploaded document states the client's priorities; the review was skipped as designed. Diagnosed in Phase E2 step 1: the client claim was written but its quote reworded the source ("Burger King's" for "The company's"), so verification rightly dropped it. |

- **Bugs found and fixed:**
  - The MCP tool server starts with a cleaned environment, so on Render it had no Serper or Gemini key. The first run (`7177ec4f`) collected no evidence.
  - Evidence-collection errors were marked "recovered" when a run finished, which hid that first failure.
- **Not checked yet:** the client-IP check behind proxies, deferred to Phase G.

### Run after E2 steps 0–3 (2026-12-24, run `1d783f89`)
Same documents and principal, on CrewAI 1.15.54 and `mcp` 1.30.0, with numbered-sentence claims and full reads. One measurement each.

| Measure | Result |
|---|---|
| Run wall time | 161 s (the review ran this time) |
| Gemini calls | 18 (Flash-Lite, including Advocate and Skeptic) + 1 embedding call (full reads: no query embeddings) |
| Serper credits | 0 (all cached from the earlier runs) |
| Claims | 11 verified of 12; the client's priority need verified (it was dropped in `8293f485`) |
| Result | scored 0.886, reviewed 0.949; `target_size_fit` insufficient because of the size rule (B15), not missing evidence |
| Memory | container peak 512.0 MB including file cache; API process peak 375 MB (327 in E1) |

- **The memory figures in this run are incomplete.** The container peak includes the kernel's file cache, and the "children peak" (362 MB) turned out to include the API's memory at fork time, so the tool server's real size is unknown. Fixed afterwards: program memory is sampled during the run, and the tool server records its own peak. Re-measure on the next run.
- **Seen in this run:** CrewAI 1.15.54 raised the API process peak by about 48 MB on Render. `crewai_tools` alone adds about 42 MB on import (Windows), and EDGE uses only its MCP adapter. Proposal to the owner: use `mcpadapt` directly and remove `crewai-tools`.
- **Rule 4's live smoke run for the upgrade:** passed (the run completed, and the review ran).

### Run after the `mcpadapt` swap (2026-12-24, run `819f9348`)
Same inputs, after decision 0013 (`crewai-tools` removed) and the memory instrumentation. Each figure is a single measurement.

| Memory on Render (Linux) | Before (`1d783f89`, with `crewai-tools`) | After (`819f9348`) |
|---|---|---|
| API process peak | 375 MB | 300.5 MB |
| Tool server peak (its own figure) | not measured | 97.4 MB |
| Program memory peak (container, without file cache) | not measured | 334.7 MB of 512 |
| Container peak including file cache | 512.0 MB | 376.5 MB |

- **Evidence:** 12 of 12 claims verified, and all six dimensions scored. In `1d783f89`, size had been insufficient.
- **Calls:** 13 Gemini calls and 1 embedding call before the failure.
- **Failed:** "The review tool was never called". The Auditor answered without calling the review tool (1 call where earlier runs made 2). The review tool is a plain CrewAI tool in the API process and does not go through the MCP adapter. This is consistent with Flash-Lite's minimal thinking ending tool use early (BLOCKERS B12), but one run cannot prove the cause. Fixed: when the Auditor skips the tool, the pipeline runs the same review itself and records `run_by: pipeline` with a warning step. Phase E2 step 6 makes the review a code step outright.

### Runs after decision 0012 (2026-12-25)
Same synthetic inputs. Each figure is a single measurement.

| Run | What it tested | Outcome | Gemini calls | Wall time | Program memory peak | Items verified |
|---|---|---|---|---|---|---|
| `6c121557` | E2 steps 0–7 | Do Not Pursue (rule 3); not accepted: the client upload was not read (fixed: documents read by code) | 11 | 89 s | 325.3 MB | 12/12 |
| `95c6e06e` | E2 acceptance | Monitor (rule 5) | 11 | 94 s | 375.2 MB | 15/15 |
| `e6775060` | E3 cross-check, `GROQ_MODEL` missing | Monitor (rule 5), "Not cross-checked" | 11 | 93 s | 333.0 MB | 18/18 |
| `9ec1f60a` | E3 cross-check live | Pursue (rule 6, rubric 2); "Partly cross-checked", 11 of 19 claims judged, 2 rejected; 4 Groq requests, 8,404 tokens. Fixed after: failures reported in full, one retry, and Pursue now needs confirmed claims (rubric 3) | 11 | 224 s | 341.6 MB | 21/21 |

Serper credits were 0 in all four (cached). The tool server peaked at 95.7–96.4 MB.
