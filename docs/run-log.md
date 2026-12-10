# Run log — unattended session 1

- **Session start:** Thu Dec 10 08:49:00 IST 2026 (from `date`)

## T0 — Verify and baseline (started 08:49 IST)
- `git ls-remote --tags --heads origin`:
  - `refs/heads/main` 4907250
  - `refs/heads/release/v1.x` 4907250
  - `refs/tags/v1.0.0` (annotated, 728ae85 -> commit 4907250)
  - Result: tag `v1.0.0` and branch `release/v1.x` exist on the remote. Not touched.
- A `.env` file exists in the working folder. Not read, not printed. It is not tracked by git (`git ls-files` does not list it). Logged in `docs/BLOCKERS.md`.
- Environment: no venv was active. An existing `venv/` (Python 3.13.0, created from the system interpreter) already holds the full runtime stack (crewai 1.11.0, crewai-tools 1.11.0, mcp 1.26.0, SQLAlchemy 2.0.48, torch, chromadb). **Decision:** reuse `venv/` instead of creating `.venv`, because rebuilding torch/chromadb would be slow and network-heavy. `.gitignore` already covers both names.
- Installed pre-approved dev tools into `venv/` on 2026-12-10 (licences read from each package's `METADATA` `License-Expression`, because `pip show` printed an empty `License` field):
  - pytest 9.2.0 (MIT), ruff 0.17.6 (MIT), alembic 1.20.1 (MIT; pulled in Mako 1.4.3). SQLAlchemy 2.0.48 (MIT) was already installed.
- Baseline `pytest -q`: **no tests ran** (0 collected). The only test file, `test_autogen.py`, is a script with no `test_` function.
- Mistake, logged for honesty: before reading it closely I ran `python test_autogen.py` directly once. It builds the AutoGen reviewer (Groq endpoint) and tried to run it; the run ended with `UnicodeEncodeError` from the Windows console while printing a check mark. It may have attempted one outbound request to Groq. Not repeated. It may also have appended an entry to the untracked `error_log.json`.
- Change: `test_autogen.py` now has a module-level `pytest.mark.skip` (reason: calls a live LLM API) and a `test_autogen_review_live` wrapper; the AutoGen import moved inside `main()` so collection stays offline. Not deleted. Result: `1 skipped`.
- Branch: created `phase-1-hygiene` from `main` before any commit, so T0's commit lands there (nothing committed to `main`).
- T0 finished 08:55 IST.

## Phase 1 — Hygiene (started 08:54 IST, branch phase-1-hygiene)
- `.gitignore`: added `data/`, `rag/vector_store/`, `uploads/`, `runs/`, SQLite files (`*.db`, WAL/SHM, `*.sqlite*`), `*.log`, `logs/`, `.ruff_cache/`, `.env.*` (except `.env.example`). `.venv/`, `venv/` and `.env` were already listed.
- `LICENSE`: MIT added (README badge already claimed MIT). Holder written as the git user name `krish2213`; owner may change it.
- `requirements.txt`: replaced the UTF-16 full `pip freeze` (≈190 lines, incl. Windows-only `pywin32`) with 22 direct dependencies pinned to the installed versions. Dev tools in `requirements-dev.txt`. Verified offline with `pip install --no-index --dry-run -r requirements-dev.txt` (exit 0: every pin is satisfied by the installed venv). `autogen-ext[openai]` was replaced by `autogen-ext` + `openai` because the extra also wants `aiofiles`, which is not installed. A fresh install on Linux was **not** verified (offline).
- Found: `pypdf` is not installed, but `PyPDFLoader` needs it, so PDF upload cannot work in this venv. Not added (not pre-approved) → BLOCKERS B4.
- Env names: added `config.py` (`gemini_model()`, `gemini_api_key()`, `ConfigError`). All 7 agents now use one `GEMINI_API_KEY` and `GEMINI_MODEL`; no model name is hard-coded (missing `GEMINI_MODEL` raises a clear error). NewsAPI path removed from `mcp_server.py`; the news tool now returns an explicit `error` until the Serper adapter (2B). `.env.example` rewritten; `tests/test_config.py` checks that every name the code reads is in `.env.example` and that no NewsAPI name remains.
- `pyproject.toml`: pytest (`testpaths`) and ruff (E, F, W, I, B; E501 ignored; line length 100). Applied `ruff format` and `ruff check --fix` to all Python files.
  - Caught a behaviour change from import sorting: `rag/doc_retriever.py` imported `Chroma` from both `langchain_community` and `langchain_chroma`; sorting would have made the deprecated one win. Removed the `langchain_community` import so the effective class is unchanged (`langchain_chroma.Chroma`).
- Checks: all modules `py_compile`; `import main` works offline (`HF_HUB_OFFLINE=1`). `ruff check .` → All checks passed; `ruff format --check .` → 22 files already formatted; `pytest -q` → 5 passed, 1 skipped.

## Phase 2A — Core correctness (started 08:58 IST, branch phase-2-correctness)
- Characterization first: `tests/test_characterization_review.py` pinned v1's rescoring arithmetic, JSON extraction and breakdown flattening; `tests/test_characterization_scoring.py` pinned `calculate_relevance_score` with a fake embedder, including v1's 0.30 fallback (score 0.86 for one missing size field) and that `proceed` was a `numpy.bool_`. Two of my first expectations were wrong (I mis-added a sum; I assumed a plain bool) and were corrected to match real behaviour before any change.
- Failed review → explicit failed state: pure logic moved to `edge/review.py` (`parse_findings`, `apply_deterministic_rescore`, `finalize_review`). A reviewer exception or output with no parseable `findings` JSON gives `review_status="failed"`, `classification="review_failed"`. The tool stores its result on `last_result`; `main.py` reads that (not the auditor agent's paraphrase) and stops the run as `failed` with `Review step failed: ...` in the run record, the API (`error_message`, `review_status`, `partial_output`) and the step timeline (`kind="error"`). If the tool was never called, the run also fails.
  - Small behaviour changes in the rescore, logged here: findings with an invalid direction no longer count as "reviewed"; dimensions without evidence are never adjusted; the extra summary sentence ("Overall partnership fit stronger…") was dropped.
- Repository: `edge/db.py` (6 tables: runs, run_steps, run_artifacts, run_errors, tool_logs, uploads), `edge/repository.py` (`RunRepository` protocol + `SqlRunRepository`, `init_db`, `get_repository`), Alembic `migrations/versions/0001_initial_run_storage.py` (autogenerated, checked by a test that compares it to the models). SQLite uses WAL (tested). `main.py`/`api.py` no longer write any per-org JSON file; v1's global `_pipeline_state` and `_live` are gone (hooks use `edge/run_context.py`).
- Per-run documents: client uploads are staged (`uploads/staging/`), claimed by the next `/api/run` (or by explicit `upload_ids`), moved to `runs/<run_id>/client_docs/` and indexed into `rag/vector_store/runs/<run_id>` collection `client_<run_id>`. The MCP subprocess receives the run's store via env; with no store, client retrieval returns nothing (never another run's documents). Chunk ids are `sha256(file hash:chunk index)`, so re-indexing upserts (tested: count unchanged after re-index and after adding an identical copy). Filenames are sanitised to a basename with an allowed extension. Retention cleanup (`EDGE_RETENTION_DAYS`, default 7) runs at API startup.
- `insufficient_evidence`: `edge/scoring.py` (`combine_dimensions`) replaces the 0.30 fallback; see `docs/decisions/0002-insufficient-evidence.md`. Embedding provider moved behind `edge/embeddings.py` (lazy load, `set_embedder` for fakes) — this also stops the model loading at import time.
- Errors: `error_handler.log_error` now writes one structured log line and a `run_errors` row; if the row cannot be written, that is logged with `logger.exception` (not swallowed). `error_log.json` writing removed. Hook `except Exception: pass` blocks now `logger.exception`. `print_termination_message` (an empty no-op) removed.
- Frontend impact recorded in `docs/api-changes.md`.
- API pre-warm of the embedding model moved from import time to `__main__` (importing `api` no longer loads a model or touches the network).
- Added runtime pins `SQLAlchemy==2.0.48` and `alembic==1.20.1` (both MIT) to `requirements.txt`; offline pin check (`pip install --no-index --dry-run`) exit 0.
