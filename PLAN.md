# EDGE — Phased Plan (zero cost)

Work top to bottom. Do not start a phase until the previous one meets its acceptance criteria. Read `CLAUDE.md` first; hosting details are in `DEPLOYMENT.md`. The first unattended session (about 4 hours) covers Phase 0 verification, Phase 1, Phase 2 and Phase 3 offline; its exact scope and rules are in `RUN_BRIEF.md`.

## First release (v2.0) scope
- **In:** Phases 0–5, a reduced Phase 7 (Run, Review, Approval), basic CI from Phase 8, static replay from Phase 10, and the README from Phase 11. Phase 9 (v1 baseline) is optional within this release.
- **Later:** Postgres, a live backend, tracing, the release pipeline, the Audit log and Evaluation results screens, and the remaining Phase 6 items.

## Phase 0 — Freeze legacy (do this before any other edit)
- [x] The tag `v1.0.0` and branch `release/v1.x` are already pushed. Verify they exist on the remote; do not recreate them.
- [ ] Protect `release/v1.x` (no force-push, PRs only).
- [ ] Write `docs/v1-known-limitations.md` (global state, shared client documents, deprecated model name, no evaluation, "debate" is a single reviewer).
- [ ] Confirm v1 still runs locally from the tag as-is. Record what works and what fails.
**Accept:** the tag and branch exist on the remote; v1 can be rebuilt from the tag.

## Phase 1 — v2 baseline and hygiene (on `main`)
- [ ] `.gitignore`: add `data/`, `rag/vector_store/`, upload folders, run databases, logs.
- [ ] Add a `LICENSE` file matching the README claim.
- [ ] Trim `requirements.txt` to direct dependencies; remove Windows-only and unused packages; pin exact versions.
- [ ] Make `.env.example` match the names the code reads (search key, Zoho domain, LLM key, model name). Remove `NEWS_API_KEY`; add the Serper key.
**Accept:** a fresh clone installs on Linux and starts; no secret or data file is tracked.

## Phase 2 — Correctness
- [ ] A failed review is a visible failed state, never "no adjustments".
- [ ] Replace global pipeline state and per-org JSON files with a database keyed by `run_id`, behind a SQLAlchemy repository layer with Alembic migrations (`DATABASE_URL` selects SQLite or Postgres), plus a backup/export script.
- [ ] Scope client documents and Chroma collections per run; no duplicate chunks on re-upload; sanitise filenames.
- [ ] Missing data becomes `insufficient_evidence` (remove the 0.30 fallback).
- [ ] CRM: region from env, cache the access token, custom fields instead of Rating misuse, upsert with duplicate check, and a mock adapter for public deployments.
- [ ] Replace silent `except: pass` with logged, surfaced errors; lock or replace `error_log.json`.
- [ ] Restrict CORS; validate upload types and sizes.
- [ ] Add `GET /healthz` and `GET /api/version`; structured JSON logs with request IDs.
- [ ] Replace NewsAPI with Serper's news endpoint (its free plan is development-only); cache results in the database and log credits used per run (the 2,500 free credits are one-time).
- [ ] LLM budget: count calls per node and per run, cache responses keyed by a hash of model, prompt and input, default to a Flash-Lite model, retries with backoff, and a daily budget guard that stops a run cleanly. Record calls per run in the README.
- [ ] Delimit and label untrusted text (web, news, uploads) in every prompt.
- [ ] Guard: only synthetic or public data may reach the LLM (free-tier inputs may be used by Google to improve its products); document this.
**Accept:** unit tests cover each fix; two runs cannot affect each other.

## Phase 3 — Scoring you can defend
- [ ] Pydantic schemas for size, financial and risk; rules compare numbers and enums.
- [ ] Embeddings only for demand-to-service fit.
- [ ] Python recompute of the Scorer's output; mismatches are overridden and logged.
- [ ] **Evidence verification.** Every factual claim used in scoring carries a `source_id` and an exact `quote`. Deterministic Python normalises whitespace, case and unicode, then checks the quote is a substring of the stored source text. A failing claim is dropped and logged. A dimension with no verified claims becomes `insufficient_evidence`. No new dependency and no extra LLM call (request quotes in the same structured-output call).
- [ ] Tests for verification: exact match, whitespace and case differences, missing quote, wrong source, all claims dropped. Report the share of claims failing verification per run and in the evaluation.
- [ ] Remove demo-domain text and upward-leaning wording from prompts.
**Accept:** scoring is reproducible from stored inputs; unit tests for every dimension; verification failures are visible in the run record.

## Phase 4 — Evaluation harness
- [ ] Scaffold the harness and a template CSV. The owner writes the labels **before seeing v2's output**, aiming for 30 pairs (10–15 is the minimum useful set).
- [ ] Compare baselines: fuzzy match, embeddings only, hybrid, and v1. Label the v1 column "v1 code on a newer model" (the original Gemini 2.5 Flash is deprecated).
- [ ] Metrics: agreement with labels, repeat-run stability, how often review changes a verdict, and the share of claims failing evidence verification.
- [ ] Ablation: v2 with and without the Advocate/Skeptic debate. Report honestly if the debate does not help.
- [ ] Size runs to the LLM quota: recorded or mocked responses for CI; live runs in batches over several days; log calls used.
- [ ] Results table in `README.md`.
**Accept:** one command reproduces the results table from recorded responses.

## Phase 5 — Workflow and review step
### Phase 5a — Review step (done; merged in PR #4)
- [x] Advocate and Skeptic roles plus the deterministic arbiter behind `review(company, client, score, verified_claims) -> ReviewResult` (`edge/review.py`; decision note 0004).
- [x] Advocate and Skeptic may cite only claims that passed evidence verification (by `source_id`, same dimension); the arbiter ignores unverified claims.
- [x] Bounded rescoring: at most `EDGE_REVIEW_MAX_CHANGE` (default 0.10) per dimension score; `EDGE_REVIEW_DEBATE=off` for an ablation (no calls, no adjustment).
- [x] The auditor agent's tool calls `review()`; the result comes from code, never from agent text. All 7 CrewAI roles kept.
- [x] Remove AutoGen and Groq; single Gemini provider via env.
- [x] Verified live once (owner's smoke run 2d376f15, 2026-12-21): run completed, review completed, both roles returned parseable findings; one Advocate finding accepted (demand fit 0.48 → 0.58, score 0.709 → 0.759), none rejected. 19 Gemini calls for the full run (advocate 1, skeptic 1). One run only: not a measure of agreement with labels.

### Phase 5b — Workflow and approval
- [ ] Short spike: LangGraph wrapping the existing CrewAI agents; confirm hooks and the tool log still work.
- [ ] LangGraph outer graph with SQLite checkpoints.
- [ ] Approval interrupt, `approve` and `reject` endpoints, decision logged.
- [ ] Live progress via SSE instead of polling.
**Accept (5b):** a run can pause for approval, survive a restart, and resume.

## Phase 6 — Safety, observability, audit (later, except the item moved to Phase 2)
- Moved to Phase 2: delimit and label untrusted text in every prompt.
- [ ] Prompt-injection tests (Promptfoo) with documented results.
- [ ] Tracing with Langfuse or Phoenix after a spike confirms it works with this stack.
- [ ] Audit log table: input hash, model, prompt version, decision, approver.
**Accept:** every decision is reconstructable from the audit log.

## Phase 7 — v2 UI (first release: Run, Review, Approval only)
- [ ] First release: build only the Run, Review and Approval screens. The Review screen shows each claim with its source, exact quote and verification status. Audit log and Evaluation results screens come later.
- [ ] Apply the "clean corporate agentic" direction in `CLAUDE.md`: design tokens, light and dark themes, shadcn/ui.
- [ ] Screens: Run (live agent timeline), Review (initial vs reviewed score, Advocate/Skeptic, evidence panel), Approval, Audit log, Evaluation results.
- [ ] Demo (replay) mode banner and clear failed or insufficient-evidence states.
- [ ] Loading, empty and error states; keyboard navigation; mobile layout.
- [ ] Remove unused dependencies (`html2canvas`, `jspdf`); split the large dashboard component.
**Accept:** `npm run build` clean; keyboard-only run-through works; no unused dependencies.

## Phase 8 — Packaging and CI/CD (v2 only)
**First release: basic CI only** — a PR workflow with lint, tests, mocked eval, frontend build and secret scan, plus branch protection on `main`. Docker, image scan, the release workflow, protected deploys, Dependabot and badges come later.
- [ ] Dockerfile(s) for v2 (non-root, healthchecks, pinned base images); multi-arch if the host is Arm.
- [ ] `docker compose` for the local full stack.
- [ ] **PR workflow** on every pull request to `main`: lint, tests, mocked eval, frontend build, dependency review, secret scan, container image scan.
- [ ] **Branch protection** on `main`: PRs only, required checks green, no force-push; add `CODEOWNERS`.
- [ ] **Release workflow** on tags `v2.x.y`: build, scan, push the image to the GitHub container registry, create release notes from the changelog.
- [ ] **Deploy** through a protected GitHub Environment (required reviewer). The static UI deploys via the host's Git integration (preview per PR, production from `main`).
- [ ] Dependabot for Python, npm, Docker and GitHub Actions; add status badges to the README.
**Accept:** clean clone to the local stack with one command; CI green on `main`; a tag produces a scanned image and release notes; rollback is redeploying the previous tag.

## Phase 9 — v1 baseline run (optional, local only)
- [ ] Run v1 from the tag locally with the minimum change needed to work (model name, env names).
- [ ] Record v1's results on the labelled evaluation set as the baseline column in the README results table, labelled "v1 code on a newer model".
- [ ] Add a short "v1 (archived)" section to the README linking the tag and `docs/v1-known-limitations.md`.
**Accept:** the results table shows v1 vs v2 on the same labelled pairs. v1 is not deployed or maintained.

## Phase 10 — Deployment (see DEPLOYMENT.md)
- [ ] Tier 1: static v2 UI plus recorded replay on free static hosting, e.g. Vercel Hobby (works with no payment card; personal, non-commercial use). Do not run the long pipeline on Vercel Functions.
- [ ] Later (not in the first release): Tier 2 or 3 live backend, after the owner confirms account and card availability.
- [ ] Public safeguards from `CLAUDE.md`: first release is replay only, CRM off, no uploads. Rate limits and a dedicated LLM key when a live mode is added.
- [ ] Later: release flow with tag, build, scan and protected deploy.
- [ ] Smoke test after deploy: `/` loads and the replay runs. Add `/healthz` and `/api/version` checks when a live backend exists.
**Accept:** the v2 URL loads, replay works with the backend down, and live mode (if enabled) is rate limited.

## Phase 11 — Documentation
- [ ] `README.md`: problem, Mermaid architecture, quickstart, results table, limitations, link to live v2 and to the archived v1 tag. Limitations must state: demo data is synthetic or public; free-tier LLM data use; quota limits and calls per run; evidence verification proves a quote exists in the source, not that it supports the claim; the v1 baseline ran on a newer model.
- [ ] `docs/decisions/`: versioning strategy, hosting choice, scoring design, review step.
- [ ] Short demo script and recorded demo.

## Optional backlog
Postgres support, Docling spike for PDF tables, Tavily free search with caching, GEPA prompt tuning after the eval set exists, kind-validated Kubernetes manifests (one replica, no cloud cluster).
