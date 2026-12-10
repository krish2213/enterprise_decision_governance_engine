# Blockers and owner questions

Each entry: what is blocked, why, and the default applied in this unattended session.

## B1 — `.env` present in the working folder
- Found `.env` in the repo root. Per the brief it was **not read or printed**. It is git-ignored and not tracked.
- Default applied: left untouched. Owner: confirm it holds only development keys and is never copied into images or commits.

## B2 — `.venv` vs existing `venv/`
- The brief says create `.venv` if none is active. An existing `venv/` already has the full stack.
- Default applied: reused `venv/` (see run log). Owner: on a fresh Linux clone, create a new venv and install from `requirements.txt` + `requirements-dev.txt`; that fresh install was **not** verified this session (offline).

## B3 — CrewAI version
- CLAUDE.md asks to pin one tested CrewAI 1.15.x. Installed and pinned: `crewai==1.11.0`, `crewai-tools==1.11.0`, `mcp==1.26.0` (below 2.0 as required).
- Upgrading is not on the pre-approved list and cannot be tested offline. Default applied: keep 1.11.0. Owner: upgrade to a 1.15.x in an online session and run the suite plus one recorded run.

## B4 — `pypdf` missing
- `rag/doc_loader.py` uses `PyPDFLoader`, which needs `pypdf`; it is not installed, so PDF uploads fail. TXT works.
- Not pre-approved. Default applied: not added. Owner: approve `pypdf` (BSD-3-Clause per its project page — verify) or restrict uploads to TXT.

## B5 — Gemini model name
- `GEMINI_MODEL` has no default in code: the current Flash-Lite name could not be checked offline. Default applied: missing value raises a clear `ConfigError`.
- Owner: confirm the current non-deprecated Flash-Lite model ID in Google's docs or AI Studio, set it in `.env`, and record the date. Also check whether CrewAI 1.11 expects a `gemini/` prefix for that ID.

## B6 — Zoho CRM details to confirm
- Confirm in Zoho's current API docs: the `POST /crm/v2/Leads/upsert` endpoint with `duplicate_check_fields`, the `action` values in its response, and the data-centre suffixes (`com, eu, in, com.au, jp, ca, com.cn, sa`). Marked `VERIFY` in `edge/crm.py`.
- Create custom Lead fields with API names `EDGE_Score` (decimal), `EDGE_Verdict` (single line), `EDGE_Run_ID` (single line) before using `EDGE_CRM_MODE=zoho`.
- Default applied: mock adapter everywhere; nothing was sent to Zoho.
- Note: the CRM push still runs automatically at the end of a run; the approval step (`awaiting_approval`, approve/reject) is Phase 5.

## B7 — Serper news endpoint and credit cost
- Could not read Serper's docs offline. Assumed `POST https://google.serper.dev/news` with `{"q", "num"}` returning a `news` list (title, snippet, date, source), and 1 credit per request. Marked `# VERIFY endpoint` in `edge/search.py`.
- Default applied: adapter coded behind `SearchClient`, tested with fakes only. Owner: confirm the endpoint, response shape and credit cost, then do one live call and compare.

## B8 — Gemini quota numbers and CrewAI call path
- Gemini free-tier limits are per project and not published exactly. Default applied: `EDGE_LLM_DAILY_LIMIT=20` (lowest figure in CLAUDE.md). Owner: check the real limits for the chosen Flash-Lite model in AI Studio, set the env value, and record the date. Also confirm when the daily quota resets (code uses UTC midnight).
- Calls per run were not measured (no live run). Owner: after the first recorded run, read `usage.gemini.calls` from `/api/runs/<id>` and put the number in the README.
- The LLM wrapper replaces the `call` method on CrewAI's LLM instance. Confirm in one live run that all agent calls are counted (compare `usage` with AI Studio's request count).
