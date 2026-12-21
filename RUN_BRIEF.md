# RUN_BRIEF — Unattended session 1 (about 4 hours)

The owner is away and cannot answer questions. Do not ask. Do not wait. Work through the tasks below in order, commit as you go, and write a summary at the end.

## Time box
- Run `date` and write the start time to `docs/run-log.md`. Run `date` at the start of every task and log it.
- Do not start a new task after 3 hours 30 minutes. Finish or revert the current task, then write `docs/run-summary.md`.

## Operating rules
1. **Offline.** No web access, no live LLM calls, no live search, no CRM calls. Every test uses fakes or fixtures. Before running any Python file, read it and confirm it makes no network call; if unsure, do not run it. If something needs the web or a real key, code it behind an interface with a fake, log it in `docs/BLOCKERS.md`, and move on.
2. **No questions.** When `CLAUDE.md` says "ask the owner", write the question and your chosen default in `docs/BLOCKERS.md`, apply the default only if it is the safest option, and continue. Never change the "keep all 7 agents" rule.
3. **Git.** Never push. Never merge into `main`. Never touch tags or `release/v1.x`. No force operations, no amend, no reset. Stage specific paths only (`git add <paths>`), never `git add -A` or `-f`. One commit per task: `phaseN: <what>`.
4. **Secrets.** There should be no `.env` in this folder. If you find one, do not read it; log it and continue. Never print or log anything that looks like a key.
5. **Scope.** Do not edit `frontend/`. If a backend change breaks the existing frontend's calls, keep the old response shape where practical, otherwise record the change in `docs/api-changes.md`.
6. **Dependencies.** Pre-approved only: `pytest`, `ruff`, `sqlalchemy`, `alembic`. Check each licence with `pip show`, pin the exact installed version in `requirements.txt` (or a dev requirements file), and log the version and date. Any other dependency goes in `docs/BLOCKERS.md`. Removing unused packages is allowed only after grep shows no import and the tests still pass.
7. **Test discipline.** Before changing a deterministic function, write a characterization test that captures its current behaviour. Then failing test first, then the fix. Run the full suite after each task. If a task is still red after 3 attempts, run `git restore .`, log the task as blocked with the reason, and continue with the next task.
8. **Truthfulness.** Only report a test, lint or build as passing if you ran it this session. Paste the final pass/fail counts in the summary.

## Branches
Start from `main`. Create `phase-1-hygiene`. After Phase 1 is committed, create `phase-2-correctness` from it, then `phase-3-scoring` from that. Leave all branches unmerged and unpushed.

## Tasks in order

### T0 — Verify and baseline
- `git ls-remote --tags --heads origin` and confirm `v1.0.0` and `release/v1.x` exist. Log the result. Do not create them.
- Create `.venv` if none is active. **Do not run `test_autogen.py` or any file that calls an LLM or search API, even once.** Read it, mark it skipped with a reason (do not delete it), and run only the other tests with `python -m pytest`. If no other tests exist, record that and move on.

### Phase 1 — Hygiene (branch `phase-1-hygiene`)
- `.gitignore`: `data/`, `rag/vector_store/`, upload folders, run databases, logs, `.venv`, `.env`.
- Add a `LICENSE` (MIT, matching the README claim) if missing.
- Trim `requirements.txt` to direct dependencies, remove Windows-only and unused packages, pin exact versions.
- Make `.env.example` match the names the code reads. Remove `NEWS_API_KEY`; add `SERPER_API_KEY`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `DATABASE_URL`, and the Zoho variables the code actually reads.
- Add `pytest` and `ruff` config; get `ruff check` clean or list the remaining findings.

### Phase 2A — Core correctness (branch `phase-2-correctness`)
- A failed review becomes an explicit failed state surfaced in the run record and API response, never "no adjustments".
- Replace global pipeline state and per-org JSON files with a SQLAlchemy repository (default SQLite, WAL) keyed by `run_id`, with an Alembic migration. Keep it behind a small interface.
- Scope client documents and vector collections per run; stop duplicate chunks on re-upload; sanitise filenames.
- Missing data becomes `insufficient_evidence` (remove the 0.30 fallback), with tests.
- Replace silent `except: pass` with logged, surfaced errors; remove the unlocked `error_log.json` write path.

### Phase 3 — Scoring (branch `phase-3-scoring`)
- Pydantic schemas for size, financial and risk with rules over numbers and enums; embeddings only for demand-to-service fit (embedding calls behind an interface with a fake).
- Python recompute of the Scorer's output; mismatch is overridden and logged.
- Neutralise prompts: remove demo-domain text and upward-leaning wording.
- **Evidence verification** exactly as specified in `CLAUDE.md` and `PLAN.md`: source ID plus exact quote, normalised substring check, drop and log failures, `insufficient_evidence` when none remain, and the failure rate in the run record. Tests: exact match, whitespace and case differences, missing quote, wrong source, all claims dropped.

### Phase 2B — Remaining correctness (continue on `phase-3-scoring`; commit as `phase2:`)
- CRM: region from env, cached token, custom fields instead of Rating misuse, upsert with duplicate check, a mock adapter; tests with fake HTTP only.
- News: replace NewsAPI with a Serper news adapter behind an interface; response cache in the database; log credits per run; tests with fakes. Add a `# VERIFY endpoint` note and a BLOCKERS entry for the owner.
- LLM budget: per-node and per-run call counter, response cache keyed by hash of model, prompt and input, retries with backoff, daily budget guard; tests with fakes.
- Delimit and label untrusted text (web, news, uploads) in every prompt; tests that the delimiters are present.
- Restrict CORS; validate upload type and size.
- Add `GET /healthz` and `GET /api/version`; structured JSON logs with request IDs.

### If time is short, drop in this order
Phase 2B items from the bottom up, then the Phase 3 prompt rewrite. Never drop tests for what you did finish.

## Files to maintain
- `docs/run-log.md`: timestamped list of tasks started and finished, and what you decided.
- `docs/BLOCKERS.md`: each blocker with reason and the default you applied.
- `docs/api-changes.md`: any change that affects the frontend.
- `docs/v1-known-limitations.md`: write it if missing (global state, shared client documents, deprecated model, no evaluation, the "debate" is a single reviewer).

## Final deliverable: `docs/run-summary.md`
Sections: Done (per task, with commit hashes), Not done, Test and lint results (real counts from your last run), Verified, Unverified, Blockers, Decisions you made, Owner to-do (write 30 labelled pairs before seeing v2 output; confirm Serper's news endpoint; check Gemini limits in AI Studio; review and push the branches; confirm model IDs). Keep it plain and accurate.