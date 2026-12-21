# Run summary — unattended session 1

- Session start: Thu Dec 10 08:49 IST 2026. Last task started 09:38 IST; summary written about 09:42 IST (all well inside the 3h30 time box).
- All work is local. **Nothing was pushed, nothing was merged into `main`, and tags and `release/v1.x` were not touched.**
- The commits are spread over three local branches. Each branch is built on the one before it:
  - `phase-1-hygiene` builds on `main`.
  - `phase-2-correctness` builds on `phase-1-hygiene`.
  - `phase-3-scoring` builds on `phase-2-correctness` and also carries the Phase 2B commits, as the brief asked.

## Done

| Task | Branch | Commit | What |
|---|---|---|---|
| T0 — verify and baseline | phase-1-hygiene | `60ecfc3` | Confirmed on the remote that `v1.0.0` and `release/v1.x` exist. Baseline: 0 tests collected. Marked the live-API `test_autogen.py` as skipped with a reason. Wrote `docs/v1-known-limitations.md`. |
| Phase 1 — hygiene | phase-1-hygiene | `9196f5e` | `.gitignore`; MIT `LICENSE`; direct dependencies pinned in `requirements.txt` plus `requirements-dev.txt`; `.env.example` matches the env names the code reads (a test checks this); one `GEMINI_API_KEY`/`GEMINI_MODEL` setting; pytest and ruff config; ruff clean. |
| Phase 2A — core correctness | phase-2-correctness | `6c84918` | A failed review now fails the run, visibly. Run storage uses a SQLAlchemy and Alembic repository (SQLite in WAL mode) keyed by `run_id`, with no global state. Client documents and Chroma collections are scoped per run, chunk ids are deterministic and filenames are sanitised. `insufficient_evidence` replaces the 0.30 fallback. Errors are written to the database instead of being swallowed, and `error_log.json` is gone. |
| Phase 3 — scoring | phase-3-scoring | `0680fe4` | Typed Pydantic profiles and rules score size, financial, regulatory, risk and long-term. Only demand fit uses embeddings, behind an interface with a fake. Evidence verification checks each quote against the source text after normalising it. Python recomputes the Scorer agent's output and overrides it on a mismatch. Prompts were made neutral. |
| 2B — CRM | phase-3-scoring | `e9db12e` | The mock adapter is the default. The Zoho adapter has the region from env, a cached token, custom fields, upsert with a duplicate check, and fake-HTTP tests. |
| 2B — search/news | phase-3-scoring | `8b75ad0` | Serper search and news adapter. NewsAPI is removed. Responses are cached in the database and credits are logged per run. The news endpoint is marked `# VERIFY endpoint`. |
| 2B — LLM budget | phase-3-scoring | `8c8856b` | Calls are counted per node and per run. Responses are cached by a hash of model, prompt and input. Retries back off. A daily budget guard covers both the run start (429) and each stage. |
| 2B — untrusted text | phase-3-scoring | `10f4dcb` | Web, news, upload and derived text goes inside `<untrusted_data>` delimiters, and embedded tags are neutralised. All 7 agents and the reviewer are told to treat this text as data. Tests check the delimiters are present. |
| 2B — CORS/uploads | phase-3-scoring | `4e0c241` | CORS allowlist; upload type, size and content checks; an uploads on/off flag; security headers. |
| 2B — ops | phase-3-scoring | `c3bc57f` | `GET /healthz` (checks the database), `GET /api/version`, JSON logs with request IDs (`X-Request-ID`), and redaction of key-like values in logs. |
| README | phase-3-scoring | `bdf91c8` | v2 status, new endpoints and known gaps. |
| This summary | phase-3-scoring | (commit after this file) | — |

All 7 agents are kept. No roles were merged, removed or renamed.

## Not done

- Nothing from the brief's task list was dropped.
- These items are outside this session's brief and remain open:
  - LangGraph outer workflow
  - Advocate/Skeptic debate and the deterministic arbiter. The review step is still the legacy single Groq/AutoGen reviewer.
  - Approval step (`awaiting_approval` with approve/reject). The CRM push still runs at the end of a run, to the mock adapter by default.
  - Evaluation harness
  - Frontend changes (`frontend/` was not edited, as the brief requires)
  - CI
  - Static replay hosting

## Test and lint results (last run, 09:40 IST)

- `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider`: **179 passed, 1 skipped** in 32.23 s. The skipped test is `test_autogen.py`, which calls a live LLM API.
- `ruff check .`: **All checks passed!**
- `ruff format --check .`: **66 files already formatted**
- Frontend build: **not run.** The frontend was not changed.

## Verified (run this session, output seen)

- On the remote, `v1.0.0` (annotated) and `release/v1.x` point at commit 4907250.
- The full offline test suite and lint pass, with the counts above. A fixture blocks every non-loopback socket during tests, so no test reached a real API.
- Alembic migrations 0001–0003 apply to a fresh SQLite database (the test session does this).
- `.env.example` covers every env name the code reads (`tests/test_config.py`).
- The requirements install offline from the local cache. This was checked in Phase 1 with `pip install --no-index`.
- No Python file contains a NUL byte. One had been written by a shell escape; it was found and fixed.

## Unverified

- **No live end-to-end v2 run.** There were no LLM, Serper or Zoho calls this session. The rest of this list follows from that:
  - How well Gemini fills `profile` and `claims` with exact quotes.
  - The real share of claims that fail verification.
  - The real number of LLM calls per run.
  - Whether every CrewAI 1.11 Gemini call goes through the wrapped `call`.
  - Whether `BudgetExceeded` raised inside an agent stops the crew.
- Serper's news endpoint, its response shape and its credit cost (B7).
- Zoho's upsert endpoint, region suffixes and custom fields (B6).
- The Gemini model ID and quota numbers (B5, B8).
- A fresh install on a clean machine or Linux. Only the existing `venv/` was used (B2).
- That the current frontend still works against the changed API. Changes are listed in `docs/api-changes.md`, but the frontend was not run.
- Resistance to real prompt-injection attempts. The delimiters reduce the risk; they have not been tested against real attempts.
- One incident early in the session, before the test was skipped: `python test_autogen.py` was run directly once. It may have attempted a Groq call. It then crashed on a console encoding error. It was not repeated (see run log T0).

## Blockers (details in `docs/BLOCKERS.md`)

- **B1** `.env` exists in the folder. It was not read.
- **B2** Reused the existing `venv/` instead of creating `.venv`.
- **B3** CrewAI is pinned at 1.11.0, not 1.15.x.
- **B4** `pypdf` is missing, so PDF upload fails. It was not added because it is not pre-approved.
- **B5** `GEMINI_MODEL` has no default; a clear error is raised when it is unset.
- **B6** Zoho API details need confirming.
- **B7** The Serper news endpoint and credit cost need confirming.
- **B8** Gemini quota figures and the CrewAI call path need confirming.

## Decisions made

- **Uploads:** client uploads are staged and claimed by the next run, because the frontend sends no run id with the upload.
- **Run concurrency:** capped at one run at a time, checked in the database under a lock. A second run gets 409.
- **Insufficient evidence:** a dimension is `insufficient_evidence` when there are no verified claims or a required field is missing. An overall score needs coverage of at least 0.6 and a demand-fit result (`docs/decisions/0002`).
- **Scorer override:** Python recomputes the score and is authoritative. The review step uses the recomputed score, not the agent's text (`docs/decisions/0003`).
- **LLM budget:**
  - The daily limit defaults to 20, the most conservative figure in CLAUDE.md. The day window is UTC.
  - Calls that carry tools are counted but never cached, so tool side effects still happen.
  - Cache hits do not count against the quota.
- **Logs:**
  - JSON lines go to stderr; stdout stays free for the MCP protocol.
  - Request IDs supplied by the client are accepted only if they are 1–64 characters of `[A-Za-z0-9._-]`. Anything else gets a generated id.
- **Dependencies:**
  - Removed `numpy` and `scikit-learn` after grep found no imports of them.
  - Pinned `autogen-ext` and `openai` separately, because the `[openai]` extra failed to resolve offline.
- **v1 behaviour that was changed on purpose:**
  - Removed the characterization test that pinned v1's embedding-for-every-dimension scoring, because Phase 3 replaces that behaviour by design.
  - Kept the legacy `/api/health` unchanged and added `/healthz` beside it, so the current frontend is not affected.

## Owner to-do

1. **Write the 30 labelled pairs before seeing any v2 output.** Only a template is allowed from me; no labels were invented.
2. Confirm Serper's news endpoint, response shape and credit cost in Serper's docs, then make one live call (B7).
3. Check the Gemini free-tier limits for the chosen model in AI Studio, set `EDGE_LLM_DAILY_LIMIT`, and record the date (B8).
4. Confirm the current non-deprecated Flash-Lite model ID and set `GEMINI_MODEL`, checking whether a `gemini/` prefix is needed (B5).
5. Review the three branches (`phase-1-hygiene` → `phase-2-correctness` → `phase-3-scoring`), then push and merge them yourself. Nothing was pushed or merged.
6. Decide on `pypdf` (B4) and on upgrading CrewAI to 1.15.x (B3). Confirm the Zoho details and create the custom fields before using `EDGE_CRM_MODE=zoho` (B6).
7. Confirm that `.env` holds only development keys (B1).
