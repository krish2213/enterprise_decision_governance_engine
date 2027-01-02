# Blockers and owner questions

Each entry: what is blocked, why, and the default applied. Entries are kept as a record once resolved.

**Still open (2026-12-26):** B6 and B16 (Zoho scopes, custom fields and the first real push; Gemini embedding limits; Groq's and Gemini's terms for a public site; the Vercel rewrite), B12 (thinking level, watched in live runs), B17 (Groq request details, confirmed in live runs so far but not in Groq's docs) and B18's news-page metadata. All others are resolved or superseded.

## B1 — `.env` present in the working folder
- Found `.env` in the repo root. Per the brief it was **not read or printed**. It is git-ignored and not tracked.
- Default applied: left untouched. Owner: confirm it holds only development keys and is never copied into images or commits.
- Update 2026-12-21: `.env` is no longer in the working folder (existence checked only). **Closed.**

## B2 — `.venv` vs existing `venv/`
- The brief says create `.venv` if none is active. An existing `venv/` already has the full stack.
- **Closed:** development now uses `.venv`, and CI installs from scratch on Linux on every pull request.
- Default applied at the time: reused `venv/`. Owner: on a fresh Linux clone, create a new venv and install from `requirements.txt` + `requirements-dev.txt`; that fresh install was **not** verified this session (offline).

## B3 — CrewAI version
- CLAUDE.md asks to pin one tested CrewAI 1.15.x. Installed and pinned: `crewai==1.11.0`, `crewai-tools==1.11.0`, `mcp==1.26.0` (below 2.0 as required).
- Upgrading is not on the pre-approved list and cannot be tested offline. Default applied: keep 1.11.0. Owner: upgrade to a 1.15.x in an online session and run the suite plus one recorded run.
- 2026-12-22: rule 4 changed (decision 0011): move to the latest CrewAI, `crewai-tools` and `mcp` releases that pass the suite and a live smoke run, with no 1.15.x or below-2.0 cap.
- **Upgraded 2026-12-23 (Phase E2 step 0, owner-approved online install):** `crewai[google-genai]==1.15.54`, `crewai-tools[mcp]==1.15.54`, `mcp==1.30.0`. `mcp` 2.4.1 exists but both CrewAI packages require `mcp<2`, so 1.30.0 is the latest usable. Moved with them: `python-dotenv` 1.2.4 (CrewAI needs >=1.2.2), `pydantic` 2.14.4, `requests` 2.34.2 (`crewai-tools` needs newer). CrewAI no longer pulls `chromadb`, `kubernetes`, `huggingface_hub`, `tokenizers` or `docker`; it now pulls `lancedb` and `qdrant-client` (not imported by EDGE). Verified: a fresh venv installs from `requirements-dev.txt` with `pip check` clean; 445 tests pass there and in `.venv`; ruff clean; the Gemini model routing rule in `config.gemini_model()` is unchanged in 1.15.54 source. Offline memory floor (Windows): 362 → 377 MB (API 222 → 245, tool server 140 → 132). Then the tool-server trim (same day): plain-HTTPS embeddings, no `numpy` preload; floor 336 MB (tool server 91 MB). Live smoke run on Render: passed 2026-12-24 (run 1d783f89, `docs/live-runs.md`). `crewai-tools` was removed the next day (decision 0013).

## B4 — `pypdf` missing
- `rag/doc_loader.py` uses `PyPDFLoader`, which needs `pypdf`; it is not installed, so PDF uploads fail. TXT works.
- Not pre-approved. Default applied: not added. Owner: approve `pypdf` (BSD-3-Clause per its project page — verify) or restrict uploads to TXT.
- **Resolved 2026-12-21 (branch `fix-deps-and-pdf`, commit `fac77b8`):** owner approved `pypdf`; pinned `pypdf==7.4.2` (BSD-3-Clause per `pip show` metadata). PDFs are now parsed at upload; unreadable, encrypted or text-less PDFs get 400 immediately.

## B5 — Gemini model name — RESOLVED 2026-12-21
- `GEMINI_MODEL` has no default in code: the current Flash-Lite name could not be checked offline. Default applied: missing value raises a clear `ConfigError`.
- Owner: confirm the current non-deprecated Flash-Lite model ID in Google's docs or AI Studio, set it in `.env`, and record the date. Also check whether CrewAI 1.11 expects a `gemini/` prefix for that ID.
- Update 2026-12-21: checked offline in CrewAI 1.11 source. It uses the native Gemini provider only when the ID starts with `gemini-`, `gemma-` or `learnlm-`; `config.gemini_model()` now enforces this and adds the `gemini/` prefix (see B9).
- **Resolved 2026-12-21:** owner confirmed the current Flash-Lite ID from Google's docs: `gemini-3.5-flash-lite`. Documented in `.env.example` (commit `8bea3ca`); the code still has no default. A test checks the value is accepted and builds CrewAI's native Gemini client offline. Not yet called live. Behaviour notes for this model are in B12.

## B6 — Zoho CRM details to confirm
- Confirm in Zoho's current API docs: the `POST /crm/v2/Leads/upsert` endpoint with `duplicate_check_fields`, the `action` values in its response, and the data-centre suffixes (`com, eu, in, com.au, jp, ca, com.cn, sa`). Marked `VERIFY` in `edge/crm.py`.
- Create custom Lead fields with API names `EDGE_Score` (decimal), `EDGE_Verdict` (single line), `EDGE_Run_ID` (single line) before using `EDGE_CRM_MODE=zoho`.
- Default applied: `EDGE_CRM_MODE=off`; nothing was sent to Zoho. Tests use a fake Zoho.
- **Phase D (2026-12-22), per-push OAuth, India only — written from memory of Zoho's OAuth docs, not checked online; verify on the first real push (Phase G):**
  - Authorize `https://accounts.zoho.in/oauth/v2/auth` with `access_type=online`, `prompt=consent`, `response_type=code`; the callback carries `code`, `state`, `location` and `accounts-server` (or `error`). EDGE refuses any `location` other than `in` or any accounts server other than `accounts.zoho.in`.
  - Since decision 0023, to confirm on the first real sync: the scopes `ZohoCRM.modules.leads.CREATE`, `.UPDATE`, `.READ`, `ZohoCRM.modules.attachments.CREATE`, `ZohoSearch.securesearch.READ` and `ZohoCRM.users.READ` are enough for the lead search, create, update, `POST /Leads/{id}/Attachments` and `GET /crm/v2/users?type=CurrentUser` (the approver's email and name).
  - Token exchange `POST https://accounts.zoho.in/oauth/v2/token` (`grant_type=authorization_code`) returning `access_token` and `api_domain` (`https://www.zohoapis.in`); EDGE refuses any other API domain.
  - Revoke `POST https://accounts.zoho.in/oauth/v2/token/revoke?token=...`: confirm it accepts an access token (it is documented for refresh tokens). Online-access tokens expire after about an hour either way. The result is recorded per push as `token_revoked`.
  - Custom fields are written only with `ZOHO_CUSTOM_FIELDS=on`; whether the Free edition allows them is still open (B16).
- Note: the CRM push still runs automatically at the end of a run; the approval step (`awaiting_approval`, approve/reject) is Phase 5.
- Update 2026-12-21: the design changes in Phase D (decision 0006): per-push OAuth on `accounts.zoho.in`, no stored refresh token, score and verdict in the Description, `EDGE_*` custom fields only if they exist. The open checks move to B16.

## B7 — Serper news endpoint and credit cost — RESOLVED 2026-12-22
- Could not read Serper's docs offline. Assumed `POST https://google.serper.dev/news` with `{"q", "num"}` returning a `news` list (title, snippet, date, source), and 1 credit per request. Marked `# VERIFY endpoint` in `edge/search.py`.
- Default applied: adapter coded behind `SearchClient`, tested with fakes only. Owner: confirm the endpoint, response shape and credit cost, then do one live call and compare.
- 2026-12-22: Serper's playground (owner) shows the news request as `POST google.serper.dev/news`, JSON body with `q`, header `X-API-KEY`: matches the adapter. The `news` response key with `title`, `snippet`, `date` and `source` was parsed in live run 2d376f15 (21 news sources stored). A web search shows 1 credit in the playground. A news query also costs 1 credit (playground, owner-confirmed). The 2d376f15 searches were served from EDGE's cache (0 credits logged); the first uncached live run checks EDGE's credit log against Serper's dashboard.

## B8 — Gemini quota numbers and CrewAI call path
- Gemini free-tier limits are per project and not published exactly. Default applied: `EDGE_LLM_DAILY_LIMIT=20` (lowest figure in CLAUDE.md). Owner: check the real limits for the chosen Flash-Lite model in AI Studio, set the env value, and record the date. Also confirm when the daily quota resets (resolved: see B11).
- Calls per run: resolved on `scoring-hardening`. Complete run 2d376f15 (2026-12-21) used 19 Gemini calls (scorer 4 of them, before the scoring tool took only the run id). That set `EDGE_LLM_MIN_CALLS_PER_RUN` to 25 at the time. **Updated 2026-12-25:** after decision 0012 a complete run uses 11 calls (four live runs), so the default is now 16 (about 13 with outreach and a retry, plus 3).
- The LLM wrapper replaces the `call` method on CrewAI's LLM instance. Checked 2026-12-21: AI Studio showed 18 requests per day for the project and EDGE recorded 18 (runs f9c82e3b and 640a0f19), so all agent calls were counted. AI Studio showed RPD 500 for gemini-3.5-flash-lite on this project; set `EDGE_LLM_DAILY_LIMIT` from that page.

## B9 — Gemini dependencies dropped from requirements (found 2026-12-11, fixed 2026-12-21)
- Phase 1 trimmed `requirements.txt` to direct dependencies and dropped `google-genai` (and `litellm`). CrewAI installs `google-genai` only through its `google-genai` extra, so a clean install could not build any Gemini LLM: `LLM(model="gemini/...")` raised `ImportError` (LiteLLM fallback not installed). The tests did not catch it because they fake the LLM, and the Phase 1 install check ran against a venv that already had the packages.
- Fixed on `fix-deps-and-pdf` (commit `d88b6ca`): `crewai[google-genai]==1.11.0` plus `google-genai==1.65.0` (Apache-2.0; owner-approved). Verified offline only: in a fresh venv, `LLM(model="gemini/gemini-placeholder", api_key="dummy")` builds `GeminiCompletion` with outbound network blocked; a test now guards this.
- Found while checking: `LLM(model="gemini/placeholder")` still fails, by design. CrewAI sends `gemini/<x>` to LiteLLM unless `<x>` starts with `gemini-`, `gemma-` or `learnlm-`, and sends a bare `gemini-x` to its **OpenAI** provider (which would send the Gemini key to the wrong client). `config.gemini_model()` now rejects such names.
- `litellm` was not added (not approved, not needed for the native provider).
- Owner: still unverified against the real Gemini API. Do one live call with the real model ID before relying on it.

## B10 — Current frontend shows 0% for null scores
- Since Phase 2A the API returns `null` for scores when evidence is insufficient (`lead.score`, `scores.*_score`, `reasoning_breakdown.<dim>.cosine_similarity`/`weighted_score`, `scores.delta`). The old UI coerces these with `|| 0`: `ResultsDashboard.jsx` lines 77, 463, 469, 671, 840 and `utils/pdfGenerator.jsx` lines 483, 554-558, 664-665, 741. So "insufficient evidence" is shown as **0%**, and a missing delta as **+0.0%**. The UI also ignores the new `status`, `review_status` and per-dimension `status` fields.
- **Closed (Phase F):** the old UI, including these files, was removed; the new UI shows Insufficient Evidence as an outcome.
- Not fixed at the time: `frontend/` was out of scope for those sessions. Default applied: documented in `docs/api-changes.md`. Owner: the v2 UI (Phase 7) must render `null` as "Insufficient evidence", not 0%; until then do not use the old UI's numbers for runs with insufficient evidence.

## B11 — Gemini daily quota reset time — RESOLVED 2026-12-21
- `edge/llm_budget.py` counts the daily budget from **UTC midnight**. Google's reset time for free-tier daily quotas was not checked (no web access in unattended sessions; nothing checked since). If Google resets at a different time (for example midnight Pacific time), the guard may allow calls Google rejects, or block calls Google would allow, for part of each day.
- Default applied: UTC midnight plus the safety margin (`EDGE_LLM_SAFETY_MARGIN=2`). Owner: confirm the reset time in Google's docs or AI Studio and record the date; if it differs, make the reset time configurable.
- **Resolved 2026-12-21:** owner confirmed Google resets daily quotas at midnight Pacific time. `edge/llm_budget.py` now starts the quota day at midnight `America/Los_Angeles` (commit `43b3b02`), with tests for PST, PDT and both daylight-saving changes. This relies on `tzdata` on Windows. Owner approved it as a direct dependency: `tzdata==2026.6` is in `requirements.txt` (Apache-2.0 per the `License` field in its package metadata; same version as `constraints.txt`).

## B12 — `gemini-3.5-flash-lite` sampling and thinking behaviour (needs a live check)
- Per Google's docs (owner-reported 2026-12-21; not checked in this session): this model **ignores `temperature`, `top_k` and `top_p`**, and defaults to **minimal thinking**. Google warns that minimal thinking can end multi-step tool use early.
- Impact here: the Collector and Scorer agents call MCP tools over several steps, so a run may stop calling tools before all sources are gathered. That would show up as fewer sources, more `insufficient_evidence` dimensions, or a missing score — not as an error.
- Done: removed `temperature=0.0` from the Gemini LLM (it had no effect and suggested repeatable output); repeatability comes only from the response cache (commit for item 4 on `fix-deps-and-pdf`).
- Not done: no thinking-level setting was added. Checked offline in CrewAI 1.11 source: `GeminiCompletion` accepts `thinking_config` (a `google.genai` `ThinkingConfig` with `thinking_level` / `thinking_budget`); when it is not set, models 2.5+ get only `include_thoughts=True`, so the model's default (minimal) thinking level applies. Thought text may then be returned to CrewAI; how that interacts with tool calls and the response cache is unverified.
- 2026-12-24, run 819f9348: the Auditor answered without calling its review tool (1 call instead of 2). This is consistent with minimal thinking, but unproven. The pipeline now runs the review itself when this happens (`run_by: pipeline`). Since E2 step 6 (2026-12-25) the review is a code step and the Auditor and Scorer have no tools, so this can no longer happen; tool use remains only for the context agents.
- Owner: in the first live run (`scripts/smoke_live.py`), check that every tool step ran (step list and `llm_calls` by node), and compare sources and claims with what the synthetic docs contain. If tool use ends early, consider raising the thinking level (if CrewAI exposes it) and record the extra quota cost.

## B13 — First live run hung at its first tool call — FIXED 2026-12-21 (branch `fix-tool-hang`)
- Run `f9c82e3baeb44639bb5b106102bcce5e` (smoke test) stopped responding at its first tool call, after 1 Gemini call. It was marked failed (interrupted) by hand.
- Cause, found offline with a stack dump: the tool server hung while importing numpy during the call (chromadb ← langchain_chroma), while another thread was reading stdin. Likely a Windows-specific lock between the pipe read and native library start-up (inferred, not proven). The stdout channel was clean: only protocol messages.
- Fixed: native libraries are imported before the server starts (`5394359`); tool prints go to stderr (`95c2cd4`); every tool call has a time limit and a timeout fails the run (`dc3c75a`); Ctrl+C in `scripts/smoke_live.py` marks the run failed (`3d10b3d`).
- Verified: live runs complete end to end since 2026-12-21 (`docs/live-runs.md`). **Closed.**
- Was still to verify: one live smoke run end to end. Cold start of the tool server takes about 45 s on this machine (CrewAI allows 120 s).

## B14 — Advocate/Skeptic review not yet run live (Phase 5a) — first live run done 2026-12-21
- Owner's smoke run 2d376f15: review completed; both roles returned parseable JSON; 1 finding accepted, 0 rejected; 19 Gemini calls for the complete run. One run is not enough to judge reliability; keep watching for unparseable replies. Original notes below.
- The review is tested with a fake LLM only. Unknown until a live run: whether `gemini-3.5-flash-lite` returns parseable findings JSON for both roles, how often its citations pass the verified-claim check, and the real number of Gemini calls per run (expected +2 over the earlier smoke run's stages, plus retries).
- An unparseable reply fails the review and therefore the run (by design: never reported as "no adjustments"). If this happens often, the fix belongs in the prompt or in structured output, not in a lenient parser.
- Owner: run `python scripts/smoke_live.py` once, check the run's `review` artifact and `usage.gemini.by_node` (`advocate`, `skeptic`), then update `EDGE_LLM_MIN_CALLS_PER_RUN` (B8).

## B15 — `target_size_fit` was insufficient_evidence in live run 2d376f15 (investigated 2026-12-21; not a prompt or parser defect)
- Stored reason: `no scale figure known on both sides`. Both sides had a verified size claim, so evidence was not the cause; the rule had nothing to compare.
- The rule (`edge/rules.py: size_fit`) compares the client's own scale with the principal's `minimum_client_scale` (the smallest client it serves). The principal document never states a minimum client size; it states its own capacity ("supports over 4,000 QSR locations ... $420M in annual revenue"). The prompt asks for null when not stated, so `minimum_client_scale` is empty and the dimension is correctly `insufficient_evidence` under the current rule.
- What the documents do state is the reverse requirement: the client "requires partners capable of serving at least 5,000 locations", and the principal serves 4,000. The typed profiles have no field for the principal's capacity or the client's required partner capacity, so this fact cannot be scored.
- Limitation of this finding: the typed profile values of that run were not stored (fixed going forward by item 3 of branch `scoring-hardening`), so the empty `minimum_client_scale` is inferred from the reason string and the stored source text, not read directly.
- Not fixed: closing the gap means new typed fields (principal capacity; client's minimum partner capacity) and a second size rule, which is a scoring-model change, not a prompt or parser defect. Owner decision; scores were not tuned.
- 2026-12-23: superseded by decision 0012. The client's required partner capacity becomes a need in the need matrix, matched against the principal's quoted capacity (Phase E2 step 4).
- 2026-12-24: E2 step 4 adds this to the prompts (a required partner capacity is a need; a delivery capacity is a service). Whether the agents list it is confirmed in the next live run.


## B16 — Open checks for the live MVP (added 2026-12-21; each is verified when its phase is reached, not assumed)
- **Gemini project tier — RESOLVED 2026-12-22 (owner screenshots):** the key's project "EDGE v2" is on the **Free tier, no billing set up**, so calls cost $0. Google's pricing page lists `gemini-embedding-001` as "Free of charge" on the free tier ($0.15 per 1M input tokens on paid). Keep billing off; if it is ever set up, hard rule 1 applies.
- **Gemini embedding model:** `gemini-embedding-001` (chosen 2026-12-21). Still open: its free-tier RPM, TPM and RPD for this project (AI Studio rate-limits page). The Batch API's "enqueued tokens" limit does not apply: EDGE embeds synchronously.
- **Render — DONE:** deployed on the free plan (2026-12-22); peak program memory and cold start are measured in `docs/live-runs.md`.
- **Postgres — DONE:** CI runs the suite on Postgres; green for Phase C (PR #23, owner-reported 2026-12-22).
- **Vercel:** behaviour of the `/api/*` external rewrite while Render is waking (the UI retries either way); Hobby terms for a personal portfolio demo.
- **Zoho (India, Free edition):** scopes needed for `Leads/upsert` versus insert; whether Free edition allows the `EDGE_*` custom fields; the `api_domain` and `accounts-server` values returned for an India account. Checked on the first real push.
- **LangGraph + CrewAI — DONE with fakes (Phase C):** the whole crew runs in one `analyse` node; checkpointed approval interrupt tested on SQLite (locally) and Postgres (CI). Still open: the first live run through the graph (Phase E1).
- **Groq (Phase E3):** limits confirmed by the owner in the Groq console on 2026-12-25 (free plan, `openai/gpt-oss-120b`: 10 RPM, 100 RPD, 8,000 TPM, 200,000 TPD); plain HTTP through `requests`, no new package. Still open: Groq's terms for a public site. Request details: B17.
- **Gemini free-tier terms for EU, UK and Swiss users:** an outside review says the terms may require a paid plan to serve users there. Unverified; owner to read Google's Gemini API terms. Until then the demo audience is outside those regions or the risk is accepted by the owner.
- **Zoho `EDGE_Check_Status`:** new single-line custom field (decision 0012), alongside the existing `EDGE_*` fields; same Free-edition question.
- **Package pins:** backend done (`langgraph 1.3.5`, checkpointers sqlite 3.2.0 / postgres 3.3.0, `psycopg[binary] 3.3.10`, `waitress 3.0.2`). Frontend packages are pinned in Phase F.

## B17 — Groq request details to confirm on the first live cross-check (added 2026-12-25)
- Written from memory of Groq's OpenAI-compatible API, not checked online: the endpoint `https://api.groq.com/openai/v1/chat/completions`, `max_completion_tokens` covering reasoning tokens for `openai/gpt-oss-120b`, the `reasoning_effort` parameter (`low`), and `usage.total_tokens` in the response.
- Check in the first live run: `cross-check:` reads "Cross-checked" in `remote_run`, and the usage shows `groq` requests and `groq_tokens`. If a batch comes back empty with finish reason `length`, raise `GROQ_MAX_OUTPUT_TOKENS` (keeping it below `GROQ_MAX_REQUEST_TOKENS`) or lower the reasoning effort.
- Groq's terms for a public site: still open (B16).

## B18 — Serper page scraper for the Researcher (added 2026-12-26, decision 0014) — SETTLED 2026-12-26
- **Settled with one real read** (2026-12-26, `https://en.wikipedia.org/wiki/Burger_King`): `POST https://scrape.serper.dev` with `X-API-KEY` and `{"url": ..., "includeMarkdown": true}` answered HTTP 200 with `text` (str), `markdown` (str), `metadata` (dict; here only `og:*` and `title` keys), `jsonld` (dict, with `datePublished` 2003-01-04 and `dateModified` 2026-12-17) and `credits` (int, **2**). The client sends exactly this request, charges the reported credits and reads the publish date from `jsonld.datePublished` (never `dateModified`), then from publish-date metadata keys. Still to see live: a news page's metadata keys.
- Original note:
- Written without web access and not checked in Serper's docs: the endpoint `https://scrape.serper.dev` (POST `{"url": ...}` with the `X-API-KEY` header), the response fields `text`, `metadata` and `jsonld`, and a `credits` field. When a response gives no `credits`, 2 credits are charged (an outside review cited a competitor's comparison listing 2 per page).
- Update 2026-12-26: live runs 9e8f54a9 and f36ea40d each read 2 pages and confirmed a finding, so page text is read live. A news page's metadata keys are still not recorded.
- Check on the first live research run: `research` artifact steps show page text read (not empty), the `serper` usage of kind `scrape` and its credits, and a publish date taken from `structured data` or `page metadata` for at least one news page.
- If the endpoint or fields differ, only `SerperPageReader` in `edge/search.py` changes.

## B19 — Zoho Lead Description length limit (added 2026-12-29)
- Not checked in Zoho's docs (no web access this session). Since decision 0022 the Description is normally under 1,000 characters; only a person's own reason for a changed outcome, which is never cut (up to 2,000 characters), can make it longer.
- Check on the first real push: the full Description arrives in the lead unchanged. Also that `No_of_Employees`, `Email` and `Website` arrive, and that "Web Research" is a Lead Source in the account.

## B20 — Google's daily-limit answer not seen live (added 2027-01-01, decision 0017)
- The code tells a daily limit from a per-minute one by the quota id in Google's 429 (`QuotaFailure.violations[].quotaId` containing `PerDay`) and reads `RetryInfo.retryDelay`. Tests use the real `google.genai` error class with a body written from memory; no live 429 was seen and the docs were not opened this session.
- If the id is missing or named differently, a daily limit is treated as busy: 5 tries over 75 s, then `ai_busy`.
- Check on the first real 429: the `detail_json` of its `api_usage` row holds the quota id. If it differs, only `ai_problem` in `edge/failures.py` changes.

## B21 — The writers' Groq model not seen live (added 2027-01-02, decision 0021)
Groq's docs, checked by the owner on 2027-01-02, list `qwen/qwen3.8-27b` with strict JSON
schema replies and `reasoning_effort` `none`. Only the live call is open. Until then: a model Groq does not know (404) or a limit goes straight to Gemini, a refused
request is tried once more first, and a part no service can write shows a plain line made by
code. To settle: read the `writer_*` rows of `api_usage` after the first live analysis.
