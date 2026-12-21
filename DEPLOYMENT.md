# EDGE — Versioning and Deployment (zero cost)

Free-tier terms change often. Before relying on any platform below, read its current official pricing and limits page, and record the date you checked in `docs/decisions/`.

**First release deploys Tier 1 only** (static UI plus recorded replay). Tier 2, Tier 3, Postgres and the release pipeline are later.

## 1. Version strategy
| Item | v1 (legacy, archived) | v2 (current) |
|---|---|---|
| Git | tag `v1.0.0`, branch `release/v1.x` | `main`, tags `v2.x.y` |
| Deployed | no (runs locally only) | yes, at `/` |
| Changes allowed | only what is needed to run it locally as a baseline | everything in `PLAN.md` |
| Images | none | `edge-v2:<x.y.z>` and `:<sha>` |

CI/CD covers v2 only. Pull requests run checks, tags build and publish, and deploys go through a protected GitHub Environment (required reviewer) so every release is deliberate. Rollback means redeploying the previous tag. An optional static recorded replay of v1 under `/v1/` (no backend) can be added later if it is cheap; it is not required.

## 2. Hosting options
**Tier 1 — Static UIs plus recorded replay (no card, always available).**
Both UIs built as static sites and hosted for free. **Vercel Hobby is a good fit for this tier** (also GitHub Pages or Cloudflare Pages): free HTTPS on a `*.vercel.app` domain and a preview deployment for every pull request, which is a corporate-standard practice. Hobby is for personal, non-commercial use only, which is fine for a portfolio. If usage limits are exceeded the project can be paused for up to a month, so keep the replay assets small. v2 is built to the site root. The UI ships with recorded real runs, so the demo works even when no live backend exists. This is the baseline for a portfolio link.

Example `vercel.json` (verify behaviour with a smoke test):
```
{
  "rewrites": [
    { "source": "/(.*)",    "destination": "/index.html" }
  ]
}
```
Optional, when a live backend exists: add an external rewrite from `/api/(.*)` to the backend URL, or call it directly with a CORS allowlist.

**Vercel for the backend pipeline: not suitable as-is.** Vercel Functions on Hobby have a maximum duration of 300 seconds and 2 GB memory, Python bundles are limited to 500 MB uncompressed, and functions are stateless. EDGE runs take 6 to 10 minutes, carry ML dependencies likely to exceed the bundle limit, and need run state that survives restarts. Use Vercel Functions only for light endpoints (`/healthz`, `/api/version`, replay data, rate-limited proxying), and run the real pipeline on Tier 2 or 3 or locally. Re-check these limits on Vercel's current docs before deciding.

**Tier 2 (later) — Live backend on a serverless container host (needs a payment card on file).**
Google Cloud Run. Containers scale to zero. Set max instances to 1 and a request timeout above your longest run. Free tier is monthly and shared across the billing account. The filesystem is ephemeral, so keep run state disposable or replay-based. Estimate your own usage: a 6-minute run on 2 vCPU and 4 GiB is about 720 vCPU-seconds and 1,440 GiB-seconds; divide the free allowance by that. Verify the region and the current free-tier figures.

**Tier 3 (later) — One VM running the full stack (closest to a corporate single-host setup).**
Oracle Cloud Always Free Arm VM, running `docker compose` with a Caddy reverse proxy. Needs a payment card for sign-up, and capacity and region availability can block creation. Always Free Arm limits were reduced in 2026, so check the current numbers and stay inside them. Build multi-arch images. Reclamation of idle instances is possible, so keep a monitor ping and a rebuild script.

**Not recommended:** Render free (512 MB RAM, sleeps, no persistent disk), Hugging Face Docker Spaces (creation needs a paid plan), Fly.io (no free tier for new organisations), EKS or any paid managed cluster. AWS's free plan is 6 months and new customers only, so do not host a portfolio link there.

**Domain and HTTPS:** a free subdomain service plus Caddy's automatic HTTPS for Tier 3; the static hosts provide HTTPS on their own domains. Verify any free DNS provider's current terms.

## 3. Routing (Tier 3 example; verify with a smoke test)
```
your-host.example {
  encode gzip
  handle /api/*         { reverse_proxy v2-api:8000 }
  handle                { root * /srv/v2-ui ; try_files {path} /index.html ; file_server }
}
```
- Add security headers and a per-IP rate limit at the proxy.

## 4. Public safeguards
- Replay mode by default; live runs need an access code or the visitor's own key.
- Per-IP and daily run caps; one concurrent live run.
- CRM push off (mock adapter). Uploads off or tightly limited, auto-deleted.
- A dedicated LLM project and key for the public deployment, separate from the development key.
- Send only synthetic or public data to the LLM. On the free tier, Google may use inputs and outputs to improve its products and humans may review them.
- Secrets only in the host's secret store; CORS allowlist; no secrets in logs.
- Budget and usage alerts wherever a card is attached; set the lowest spend limits available.

## 5. Corporate-standard checklist
- [ ] Health (`/healthz`) and version (`/api/version`) endpoints on v2
- [ ] Structured logs with request IDs
- [ ] Container images scanned in CI, non-root, pinned base images
- [ ] Dependabot or equivalent enabled on `main`
- [ ] Release by tag; deploy via protected environment; rollback = redeploy previous tag
- [ ] Smoke tests after every deploy
- [ ] Runbook in `docs/`: how to deploy, roll back, rotate keys, tear everything down
- [ ] Decision notes: versioning, hosting choice with date checked, safeguards

## 6. Storage and durability
What v1 did (fragile): JSON and JSONL files in the repo root, one shared vector store, shared upload folders, files named from user input, and no locking.

What v2 uses:
| Data | Store | Notes |
|---|---|---|
| Runs, steps, reports, decisions, audit log | SQLite, one file, WAL mode, accessed only through a repository layer with migrations (Alembic) | Single writer, so one live run at a time. Swap to Postgres later by changing the repository layer. |
| Workflow checkpoints | SQLite checkpointer for the workflow engine (verify the package and version in a spike) | Enables pause for approval and resume after restart. |
| Document vectors | Chroma, one collection per run, deleted after a retention period | No shared collection between runs. |
| Uploads | Per-run temp directory, auto-deleted | Sanitised filenames; size and type limits. |
| Evaluation data and results | CSV/JSON in `eval/` in the repository | Small, versioned, reviewable. |
| Replay demo data | Static JSON shipped with the UI | Works with no backend. |
| Secrets | Environment or the host's secret store | Never in images or the repo. |
| Logs | JSON to stdout | Collected by the host or by compose. |

Durability by hosting tier:
- **Local or compose:** a named Docker volume plus a backup script using SQLite's online backup. Durable.
- **Static hosting (Vercel Hobby, Pages):** no database; replay data only.
- **Serverless containers (Cloud Run):** the filesystem is ephemeral, so anything written is lost on restart or scale-to-zero. Treat live-mode state as disposable, or use an external database.
- **Single VM (Oracle):** attached block storage is persistent; schedule backups off the VM. Verify the current free storage limits.

Limits to state honestly in the README: SQLite does not scale horizontally, and public live runs do not keep a durable audit trail unless an external database is added. If a durable public audit trail is wanted, use a free hosted Postgres after reading its current free-tier terms.

### 6.1 Optional Postgres for the public live mode (later)
Postgres does not remove every weakness; it moves state out of the container and the VM.

It fixes: multiple writers, state surviving restarts on serverless hosts, a durable audit trail, and durable workflow checkpoints.

It does not fix:
- **Free-tier limits.** Storage is capped (check the current numbers), compute is metered, and idle databases suspend or pause. Some providers pause a free project after a week of inactivity, which is a trap for a portfolio demo that is visited rarely.
- **Backups.** Check what restore and backup the free plan gives; schedule your own export regardless.
- **Provider changes.** Free tiers change often. Keep standard SQL and a repository layer so a move is a configuration change plus a data export.
- **Vectors and uploads.** Per-run Chroma collections and upload folders are disposable and rebuilt per run; they are not stored in Postgres unless pgvector is added deliberately.
- **Privacy.** Do not store real client data in a free third-party database. Keep public mode on synthetic or recorded data, with a retention limit.
- **Everything outside storage:** LLM quotas, serverless request time limits (use a background worker for 6 to 10 minute runs), secrets handling.

Rules: `DATABASE_URL` from the secret store; TLS required; a least-privilege database role; retention policy; tests run against Postgres in CI; local default stays SQLite for zero setup.

## 7. LLM and search quotas
- **Gemini free tier:** limits are per project and shown only in AI Studio. Third-party reports from mid-2026 put it near 20 requests per day for Flash models and 500 per day for Flash-Lite, and Google has changed limits several times, so verify and record the date. Free-tier inputs and outputs may be used by Google to improve its products, so use synthetic or public data only.
- **Plan around it:** count LLM calls per run (N). Runs per day is roughly the daily limit divided by N. Example only: with N = 30 and 500 requests per day, about 16 runs a day; an evaluation of 30 pairs repeated 3 times is about 2,700 calls, roughly five days of quota. Measure the real N before sizing anything.
- **Reduce calls:** response cache in the database, a Flash-Lite default, recorded responses for CI and replay, live evaluation runs in daily batches, and a budget guard that stops a run cleanly.
- **If 7 agents cost too many calls:** ask the owner before changing the agent rule.
- **Search and news:** Serper's news endpoint replaces NewsAPI (its free plan is development-only and cannot be used in staging or production, including internally). Serper's 2,500 free credits are one-time: cache every result and log credits used per run.

