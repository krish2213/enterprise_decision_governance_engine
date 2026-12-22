# EDGE — Phased Plan (zero cost, live MVP)

Work top to bottom, one phase per branch. Read `CLAUDE.md` first; hosting details are in `DEPLOYMENT.md`; why the plan changed is in `docs/decisions/0005`–`0008`.

## First release (v2.0) scope — redrafted 2026-12-21
The owner changed the direction from a replay-only demo to a **live, end-to-end MVP**, used for 2–3 demos a day:
- **In:** real live runs on the deployed site (behind an access code), all 7 agents, LangGraph workflow with an approval step, real Zoho CRM push (India data centre) after human approval, Postgres in production, the corporate UI (Home, New analysis, Run, Review, Approval), basic CI, hosting on Vercel (frontend) + Render free (backend) + Neon (database), README with measured facts and limitations.
- **Dropped:** the replay-only public mode, the mock CRM in deployments (it stays as a test fake), the 30-pair labelled evaluation and its results table, local Docker / docker compose.
- **Later:** tracing, Promptfoo injection tests, SSE progress (polling for now), the Audit log screen, image publishing and protected deploys, the optional v1 baseline run.
- **Competition (added 2026-12-22):** after v2 is complete the owner plans to submit EDGE to the Dubai Chamber Digital "Create AI Agent" competition. Rules, deadline and criteria are not yet recorded here; Phase E2 deepens the agent behaviour judges will look at.
- **No accuracy claims:** without owner-written labels there is no measure of agreement; the README reports only measured facts (calls per run, citation pass rate, cold-start time).

## Done before the redraft
- **Phase 0 — Freeze legacy:** tag `v1.0.0` and branch `release/v1.x` exist on the remote; `docs/v1-known-limitations.md` written. Not verified: branch protection on `release/v1.x`; v1 rebuilt from the tag.
- **Phase 1 — Hygiene** (`9196f5e`): `.gitignore`, MIT `LICENSE`, pinned direct dependencies, `.env.example` names.
- **Phase 2 — Correctness** (`6c84918`…`7752479`): run-scoped repository with Alembic, failed-review state, per-run documents, `insufficient_evidence`, CRM adapters, LLM budget, Serper with cache, untrusted-text delimiters, CORS and upload validation, `/healthz`, `/api/version`, JSON logs with request ids.
- **Phase 3 — Scoring** (`0680fe4`, `scoring-hardening`): typed rule scoring, evidence verification, Python recompute, scoring tool reads stored contexts only, typed profiles stored per run.
- **Phase 5a — Review step** (PR #4): Advocate, Skeptic and the deterministic arbiter; verified live once (run 2d376f15, 19 Gemini calls).
- **CI** (PR #5): ruff, pytest, frontend build, secret scan; Dependabot opens no PRs.

## Phase A — Redraft the plan (`plan-live-mvp`, docs only)
- [x] `PLAN.md`, `DEPLOYMENT.md`, `CLAUDE.md`, README scope; decision notes 0005–0008; `docs/BLOCKERS.md` open checks.
**Accept:** the docs describe one consistent live-MVP plan; no doc still promises replay-only, a mock CRM in deployment, the evaluation table or Docker.

## Phase B — Fit the free backend (`render-ready`)
- [x] Gemini embedding API behind `edge/embeddings.get_embedder()`; model from `GEMINI_EMBED_MODEL` (`gemini-embedding-001`); cached and counted per run (provider `gemini_embed`). `sentence-transformers`, `langchain-huggingface` and PyTorch removed.
- [x] Vectors stored in the database (`doc_chunks` table, migration 0005) instead of Chroma; principal documents survive restarts. `langchain-chroma` removed.
- [x] Postgres driver (`psycopg[binary]==3.3.10`); `pool_pre_ping` and `pool_recycle` for non-SQLite URLs; CI runs the suite against Postgres too (first run happens on GitHub, not checked locally).
- [x] `edge/serve.py` (`waitress==3.0.2`) and `render.yaml` (free plan, health check `/healthz`).
- [x] `/api/run` uses only the uploads it names; at most 15 LLM requests per minute.
- [x] Memory floor measured offline on Windows (`scripts/measure_memory.py`): API process 222 MB + tool server 139 MB = 361 MB of 512 MB. Not a real run's peak; Render (Linux) is measured in Phase G.
**Accept:** tests pass on SQLite (345 passed, 2026-12-21) and on Postgres in CI; the backend starts with `python -m edge.serve`; memory floor recorded.

## Phase C — LangGraph workflow and approval (`phase-5b-langgraph`)
- [x] Spike: one CrewAI crew as a LangGraph node, checkpointed, interrupted and resumed (tests with fakes; no live run through the graph yet).
- [x] Graph (`edge/graph.py`): analyse → approval interrupt → CRM push (or rejected). All 7 agents kept, inside one `analyse` node (decision 0008, update 2026-12-22). Checkpoints in the same database, keyed by `run_id`. Postgres checkpointer runs only in CI so far.
- [x] No automatic CRM push: runs end in `awaiting_approval`.
- [x] `POST /api/runs/{id}/approve` and `/reject` record who, when, reason, score and verdict; `decisions` and `audit_log` tables (migration 0006). Not yet behind the access code (Phase E).
**Accept:** a run pauses for approval, survives a backend restart and resumes; reject ends it; every decision is in the audit log.

## Phase D — Zoho CRM via OAuth, India (`zoho-oauth-india`)
- [ ] Per-run OAuth: approve → Zoho login (`accounts.zoho.in`) → callback verifies a signed single-use state, exchanges the code (online access, minimal Leads scope), pushes the lead, revokes the token. No refresh token stored anywhere.
- [ ] Non-India accounts get a clear "India accounts only" message. Region stays configurable for later.
- [ ] Score, verdict and run id go in the lead's Description; `EDGE_*` custom fields only if they exist.
**Accept:** OAuth state, callback and push are tested with fakes; the first real push is recorded in `docs/BLOCKERS.md`.

## Phase E — Access code and public safety (`access-and-public-safety`)
- [ ] `EDGE_ACCESS_CODE` required to start runs, upload, set up the principal, approve, reject and connect Zoho. Wrong-code attempts rate limited per IP; `EDGE_DAILY_RUN_CAP`; one live run at a time.
- [ ] Without the code: read-only browsing of real past runs (`GET /api/runs`, `GET /api/runs/{id}` with timeline, evidence, review, decision and CRM result), redacted.
- [ ] Data notice on the input form: public or synthetic documents only.
**Accept:** every protected route refuses without the code; read-only routes leak no keys or long document text beyond the quoted excerpts.

## Phase E2 — Agent depth and claim support (`agent-depth`) — owner-approved 2026-12-22
- [ ] Scorer and Auditor do useful work instead of retyping tool output that code overrides: the Auditor writes the plain-language review summary for the approver; the Scorer states which evidence gaps matter most for the verdict. Numbers still come from code. All 7 agents kept; no extra calls.
- [ ] Gap loop: when a dimension is `insufficient_evidence`, a collector agent chooses targeted searches and retries once, within the LLM and Serper budgets; calls counted under their own node.
- [ ] Claim-support check (layer 2 after the exact-quote check): one batched Gemini call judges whether each verified quote supports its statement. A "no" flags and down-weights the claim on the Review screen; it is never deleted silently (the judge can be wrong). Support rate reported per run.
**Accept:** tests with fakes for all three; calls per run re-measured on one live run and `EDGE_LLM_MIN_CALLS_PER_RUN` updated from the measurement.

## Phase F — Corporate UI (`phase-7-ui`)
- [ ] Design system: CLAUDE.md tokens, light and dark themes, self-hosted IBM Plex Sans and Source Serif 4, shadcn/ui on Tailwind, 8-px grid, one page-header pattern, numbers right-aligned in tabular figures, no gradients.
- [ ] Wake-up experience: the shell renders at once; the backend is pinged on first load; a calm status strip with elapsed time and a skeleton of the real page while the free server starts; actions disabled with the reason until ready.
- [ ] Screens: Home (real past runs), New analysis, Run (agent timeline with status, duration, calls), Review (scores and claims left, source text with the exact quote highlighted right; support-check flags; Advocate/Skeptic; demand fit labelled "relative similarity, not calibrated"), Approval (approve or reject with reason, then Connect Zoho CRM).
- [ ] Loading, empty and error states; keyboard navigation; visible focus; mobile layout. Remove the v1 wizard, `recharts`, the PDF export and unused packages.
**Accept:** `npm run build` clean; keyboard-only run-through works; no unused dependencies.

## Phase G — Deploy live (`deploy-live`)
- [ ] Owner: Neon project, Render Blueprint, Vercel project `edge-business`, Zoho API Console client (zoho.in), secrets in each host. Claude: `render.yaml`, `frontend/vercel.json`, checklists.
- [ ] Smoke on the live URLs: `/healthz`, `/api/version`, one full run, approve, lead visible in Zoho. Record calls per run, peak memory and cold-start time.
**Accept:** the full flow works on `edge-business.vercel.app` with the backend asleep at the start.

## Phase H — Documentation
- [ ] README: problem, Mermaid architecture, live URL, quickstart (`python -m edge.serve`, `npm run dev`), measured facts, limitations (free-tier sleep, 512 MB, quota, free-tier LLM data use, a quote existing in a source does not prove it supports the claim), link to the archived v1 tag.
- [ ] Decision notes kept current; short demo script.

## Optional backlog
Scoring calibration (graded rule steps, demand-fit rescaling against a reference; needs real outcomes first), scoring version stamped on each run, Tracing (Langfuse or Phoenix), Promptfoo injection tests, SSE progress, Audit log screen, release pipeline, v1 baseline run, principal-capacity size rule (B15), CrewAI 1.15.x upgrade (B3), Docling for PDF tables.
